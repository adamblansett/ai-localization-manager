from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import get_project_or_404
from app.catalogs.diff import compute_text_hash
from app.catalogs.formats import (
    BundleFormat,
    ParsedBundleEntry,
    bundle_extension,
    serialize_bundle,
)
from app.catalogs.importer import apply_bundle_import
from app.core.config import Settings
from app.core.security import EDITOR_ROLES
from app.db.session import get_app_settings, get_db
from app.integrations.git_sync import (
    default_pr_branch_name,
    fetch_github_file,
    open_github_localization_pr,
)
from app.models.localization import (
    GitIntegration,
    QaFinding,
    SourceKey,
    TranslationEntry,
    User,
)
from app.review.service import evaluate_ci_gate, record_audit_event
from app.schemas.localization import (
    GitExportPrFile,
    GitExportPrRequest,
    GitExportPrResponse,
    GitIntegrationRead,
    GitIntegrationUpsert,
    GitPullRequest,
    GitPullResponse,
)

router = APIRouter(prefix="/projects/{project_id}/git", tags=["git-sync"])


def _to_git_read(cfg: GitIntegration) -> GitIntegrationRead:
    return GitIntegrationRead(
        id=cfg.id,
        project_id=cfg.project_id,
        provider=cfg.provider,
        repository=cfg.repository,
        branch=cfg.branch,
        source_path=cfg.source_path,
        target_path_template=cfg.target_path_template,
        bundle_format=cfg.bundle_format,
        last_synced_sha=cfg.last_synced_sha,
        last_synced_at=cfg.last_synced_at,
        created_at=cfg.created_at,
        updated_at=cfg.updated_at,
    )


@router.get("", response_model=GitIntegrationRead | None)
async def get_git_integration(
    project_id: str,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> GitIntegrationRead | None:
    """Retrieve the configured Git repository sync settings for a project."""
    project = await get_project_or_404(session, project_id)
    cfg = (
        await session.execute(
            select(GitIntegration).where(GitIntegration.project_id == project.id)
        )
    ).scalar_one_or_none()
    return _to_git_read(cfg) if cfg is not None else None


@router.put("", response_model=GitIntegrationRead)
async def upsert_git_integration(
    project_id: str,
    payload: GitIntegrationUpsert,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> GitIntegrationRead:
    """Configure or update GitHub/GitLab repository sync settings."""
    project = await get_project_or_404(session, project_id)
    cfg = (
        await session.execute(
            select(GitIntegration).where(GitIntegration.project_id == project.id)
        )
    ).scalar_one_or_none()

    if cfg is None:
        cfg = GitIntegration(
            project_id=project.id,
            provider=payload.provider,
            repository=payload.repository.strip(),
            branch=payload.branch.strip(),
            source_path=payload.source_path.strip(),
            target_path_template=payload.target_path_template.strip(),
            bundle_format=payload.bundle_format,
        )
        session.add(cfg)
    else:
        cfg.provider = payload.provider
        cfg.repository = payload.repository.strip()
        cfg.branch = payload.branch.strip()
        cfg.source_path = payload.source_path.strip()
        cfg.target_path_template = payload.target_path_template.strip()
        cfg.bundle_format = payload.bundle_format

    await session.flush()
    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="git.configured",
        entity_type="git_integration",
        entity_id=cfg.id,
        details={"repository": cfg.repository, "branch": cfg.branch},
    )
    await session.commit()
    await session.refresh(cfg)
    return _to_git_read(cfg)


@router.post("/pull", response_model=GitPullResponse)
async def pull_from_git(
    project_id: str,
    payload: GitPullRequest,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> GitPullResponse:
    """Pull the source bundle from Git (or simulated snapshot) and run key-diff import."""
    project = await get_project_or_404(session, project_id)
    cfg = (
        await session.execute(
            select(GitIntegration).where(GitIntegration.project_id == project.id)
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configure a Git integration before pulling source bundles.",
        )

    if payload.simulated_content is not None:
        content = payload.simulated_content
        sha = payload.commit_sha or compute_text_hash(content)[:12]
    else:
        try:
            content, sha = await fetch_github_file(
                repository=cfg.repository,
                branch=cfg.branch,
                path=cfg.source_path,
                settings=settings,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to fetch '{cfg.source_path}' from {cfg.repository}: {exc}",
            ) from exc

    fmt = cast(BundleFormat, cfg.bundle_format)
    try:
        import_res = await apply_bundle_import(
            session,
            project=project,
            content=content,
            fmt=fmt,
            locale=project.source_locale,
            is_source=True,
            actor=current_user.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    cfg.last_synced_sha = sha
    cfg.last_synced_at = datetime.now(UTC)
    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="git.pulled",
        entity_type="git_integration",
        entity_id=cfg.id,
        details={"repository": cfg.repository, "commit_sha": sha},
    )
    await session.commit()

    return GitPullResponse(
        repository=cfg.repository,
        branch=cfg.branch,
        source_path=cfg.source_path,
        commit_sha=sha,
        import_result=import_res,
    )


@router.post("/export-pr", response_model=GitExportPrResponse)
async def export_localization_pr(
    project_id: str,
    payload: GitExportPrRequest,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> GitExportPrResponse:
    """Validate release gate, serialize locale bundles, and preview or open a Git PR."""
    project = await get_project_or_404(session, project_id)
    cfg = (
        await session.execute(
            select(GitIntegration).where(GitIntegration.project_id == project.id)
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configure a Git integration before exporting a PR.",
        )

    source_keys = list(
        (
            await session.execute(
                select(SourceKey)
                .where(SourceKey.project_id == project.id)
                .order_by(SourceKey.key_name.asc())
            )
        ).scalars()
    )
    translations = list(
        (
            await session.execute(
                select(TranslationEntry).where(TranslationEntry.project_id == project.id)
            )
        ).scalars()
    )
    open_errors = set(
        (
            await session.execute(
                select(QaFinding.translation_id).where(
                    QaFinding.project_id == project.id,
                    QaFinding.resolved.is_(False),
                    QaFinding.severity == "error",
                )
            )
        ).scalars()
    )

    gate = evaluate_ci_gate(
        project=project,
        source_keys=source_keys,
        translations=translations,
        error_translation_ids=open_errors,
        fail_on_missing=True,
        fail_on_stale=True,
        fail_on_qa_errors=True,
        require_approved=payload.approved_only,
    )
    if payload.require_ci_gate and not gate.passed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"CI release gate blocked PR export ({len(gate.blocking_issues)} issue(s)). "
                "Resolve blockers or set require_ci_gate=false."
            ),
        )

    fmt = cast(BundleFormat, cfg.bundle_format)
    ext = bundle_extension(fmt)
    tr_map = {(tr.source_key_id, tr.locale): tr for tr in translations}
    files: list[GitExportPrFile] = []

    for loc in list(project.target_locales_json or []):
        entries: list[ParsedBundleEntry] = []
        for sk in source_keys:
            tr = tr_map.get((sk.id, loc))
            if tr is None or tr.status == "missing" or not tr.translated_text.strip():
                continue
            if payload.approved_only and tr.status != "approved":
                continue
            meta = dict(sk.metadata_json or {})
            meta.setdefault("source_text", sk.source_text)
            entries.append(
                ParsedBundleEntry(
                    key_name=sk.key_name,
                    text=tr.translated_text,
                    context=sk.context,
                    max_length=sk.max_length,
                    metadata=meta,
                )
            )
        rendered = serialize_bundle(entries, fmt, loc)
        target_path = cfg.target_path_template.format(locale=loc, ext=ext)
        files.append(
            GitExportPrFile(
                locale=loc,
                path=target_path,
                key_count=len(entries),
                content=rendered,
            )
        )

    head_branch = (payload.branch_name or "").strip() or default_pr_branch_name()
    title = (
        (payload.title or "").strip()
        or f"chore(l10n): sync localized bundles for {project.name}"
    )
    body = (
        f"Automated localization release export from **{project.name}**.\n\n"
        + "\n".join(f"- `{f.path}` ({f.locale}: {f.key_count} keys)" for f in files)
    )

    pr_url: str | None = None
    if not payload.dry_run:
        try:
            pr_url = await open_github_localization_pr(
                repository=cfg.repository,
                base_branch=cfg.branch,
                head_branch=head_branch,
                title=title,
                body=body,
                files=[f.model_dump() for f in files],
                settings=settings,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"GitHub PR creation failed: {exc}",
            ) from exc

    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="git.pr_exported",
        entity_type="git_integration",
        entity_id=cfg.id,
        details={
            "dry_run": payload.dry_run,
            "head_branch": head_branch,
            "files": [f.path for f in files],
            "pr_url": pr_url,
        },
    )
    await session.commit()

    return GitExportPrResponse(
        repository=cfg.repository,
        base_branch=cfg.branch,
        head_branch=head_branch,
        title=title,
        body=body,
        dry_run=payload.dry_run,
        ci_gate_passed=gate.passed,
        pr_url=pr_url,
        files=files,
    )
