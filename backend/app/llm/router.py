import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog

from app.core.config import Settings
from app.core.metrics import metrics_registry
from app.llm.pii import redact_pii, restore_pii
from app.models.localization import GlossaryTerm
from app.tm_glossary.service import TmMatchResult

logger = structlog.get_logger(__name__)

_PROTECT_TOKEN_RE = re.compile(
    r"(\{\{[^{}]+\}\}"
    r"|\$\{[A-Za-z_][A-Za-z0-9_.-]*\}"
    r"|%\([A-Za-z_][A-Za-z0-9_]*\)[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
    r"|(?<!%)%(?:\d+\$)?[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
    r"|\{[^{}]+\}"
    r"|<[^>]+>"
    r"|`[^`]+`"
    r"|https?://\S+)"
)

_PHRASE_LEXICONS: dict[str, dict[str, str]] = {
    "es": {
        "welcome back": "Bienvenido de nuevo",
        "workspace": "espacio de trabajo",
        "save changes": "Guardar cambios",
        "cancel": "Cancelar",
        "confirm": "Confirmar",
        "delete": "Eliminar",
        "settings": "Configuración",
        "billing": "Facturación",
        "invoice": "factura",
        "invoices": "facturas",
        "payment": "pago",
        "dashboard": "Panel principal",
        "team": "equipo",
        "members": "miembros",
        "account": "cuenta",
        "security": "seguridad",
        "notifications": "notificaciones",
        "review": "revisión",
        "approve": "Aprobar",
        "approved": "Aprobado",
        "export": "Exportar",
        "import": "Importar",
        "continue": "Continuar",
        "sign in": "Iniciar sesión",
        "sign out": "Cerrar sesión",
        "total": "Total",
        "updated": "actualizado",
        "your": "tu",
        "you have": "tienes",
        "open": "Abrir",
        "hello": "Hola",
        "please": "por favor",
        "check": "revisa",
        "email": "correo electrónico",
        "password": "contraseña",
        "active": "activo",
        "pending": "pendiente",
        "new": "nuevo",
        "items": "elementos",
        "item": "elemento",
        "projects": "proyectos",
        "project": "proyecto",
    },
    "de": {
        "welcome back": "Willkommen zurück",
        "workspace": "Arbeitsbereich",
        "save changes": "Änderungen speichern",
        "cancel": "Abbrechen",
        "confirm": "Bestätigen",
        "delete": "Löschen",
        "settings": "Einstellungen",
        "billing": "Abrechnung",
        "invoice": "Rechnung",
        "invoices": "Rechnungen",
        "payment": "Zahlung",
        "dashboard": "Dashboard",
        "team": "Team",
        "members": "Mitglieder",
        "account": "Konto",
        "security": "Sicherheit",
        "notifications": "Benachrichtigungen",
        "review": "Prüfung",
        "approve": "Genehmigen",
        "approved": "Genehmigt",
        "export": "Exportieren",
        "import": "Importieren",
        "continue": "Weiter",
        "sign in": "Anmelden",
        "sign out": "Abmelden",
        "total": "Gesamt",
        "updated": "aktualisiert",
        "your": "Ihr",
        "you have": "Sie haben",
        "open": "Öffnen",
        "hello": "Hallo",
        "please": "bitte",
        "check": "prüfen Sie",
        "email": "E-Mail",
        "password": "Passwort",
        "active": "aktiv",
        "pending": "ausstehend",
        "new": "neu",
        "items": "Einträge",
        "item": "Eintrag",
        "projects": "Projekte",
        "project": "Projekt",
    },
    "fr": {
        "welcome back": "Bon retour",
        "workspace": "espace de travail",
        "save changes": "Enregistrer les modifications",
        "cancel": "Annuler",
        "confirm": "Confirmer",
        "delete": "Supprimer",
        "settings": "Paramètres",
        "billing": "Facturation",
        "invoice": "facture",
        "invoices": "factures",
        "payment": "paiement",
        "dashboard": "Tableau de bord",
        "team": "équipe",
        "members": "membres",
        "account": "compte",
        "security": "sécurité",
        "notifications": "notifications",
        "review": "révision",
        "approve": "Approuver",
        "approved": "Approuvé",
        "export": "Exporter",
        "import": "Importer",
        "continue": "Continuer",
        "sign in": "Se connecter",
        "sign out": "Se déconnecter",
        "total": "Total",
        "updated": "mis à jour",
        "your": "votre",
        "you have": "vous avez",
        "open": "Ouvrir",
        "hello": "Bonjour",
        "please": "veuillez",
        "check": "vérifier",
        "email": "e-mail",
        "password": "mot de passe",
        "active": "actif",
        "pending": "en attente",
        "new": "nouveau",
        "items": "éléments",
        "item": "élément",
        "projects": "projets",
        "project": "projet",
    },
    "ja": {
        "welcome back": "おかえりなさい",
        "workspace": "ワークスペース",
        "save changes": "変更を保存",
        "cancel": "キャンセル",
        "confirm": "確認",
        "delete": "削除",
        "settings": "設定",
        "billing": "請求",
        "invoice": "請求書",
        "invoices": "請求書",
        "payment": "支払い",
        "dashboard": "ダッシュボード",
        "team": "チーム",
        "members": "メンバー",
        "account": "アカウント",
        "security": "セキュリティ",
        "notifications": "通知",
        "review": "レビュー",
        "approve": "承認する",
        "approved": "承認済み",
        "export": "エクスポート",
        "import": "インポート",
        "continue": "続行",
        "sign in": "サインイン",
        "sign out": "サインアウト",
        "total": "合計",
        "updated": "更新されました",
        "your": "あなたの",
        "you have": "現在の件数は",
        "open": "開く",
        "hello": "こんにちは",
        "please": "ご確認ください：",
        "check": "確認",
        "email": "メールアドレス",
        "password": "パスワード",
        "active": "有効",
        "pending": "保留中",
        "new": "新しい",
        "items": "件",
        "item": "件",
        "projects": "プロジェクト",
        "project": "プロジェクト",
    },
    "ar": {
        "welcome back": "مرحبًا بعودتك",
        "workspace": "مساحة العمل",
        "save changes": "حفظ التغييرات",
        "cancel": "إلغاء",
        "confirm": "تأكيد",
        "delete": "حذف",
        "settings": "الإعدادات",
        "billing": "الفوترة",
        "invoice": "فاتورة",
        "invoices": "الفواتير",
        "payment": "الدفع",
        "dashboard": "لوحة التحكم",
        "team": "الفريق",
        "members": "الأعضاء",
        "account": "الحساب",
        "security": "الأمان",
        "notifications": "الإشعارات",
        "review": "مراجعة",
        "approve": "اعتماد",
        "approved": "معتمد",
        "export": "تصدير",
        "import": "استيراد",
        "continue": "متابعة",
        "sign in": "تسجيل الدخول",
        "sign out": "تسجيل الخروج",
        "total": "الإجمالي",
        "updated": "تم التحديث",
        "your": "الخاص بك",
        "you have": "لديك",
        "open": "فتح",
        "hello": "مرحبًا",
        "please": "يرجى",
        "check": "مراجعة",
        "email": "البريد الإلكتروني",
        "password": "كلمة المرور",
        "active": "نشط",
        "pending": "قيد الانتظار",
        "new": "جديد",
        "items": "عناصر",
        "item": "عنصر",
        "projects": "المشاريع",
        "project": "مشروع",
    },
    "pt": {
        "welcome back": "Bem-vindo de volta",
        "workspace": "espaço de trabalho",
        "save changes": "Salvar alterações",
        "cancel": "Cancelar",
        "confirm": "Confirmar",
        "delete": "Excluir",
        "settings": "Configurações",
        "billing": "Cobrança",
        "invoice": "fatura",
        "dashboard": "Painel",
        "review": "revisão",
        "approve": "Aprovar",
        "export": "Exportar",
    },
    "zh": {
        "welcome back": "欢迎回来",
        "workspace": "工作区",
        "save changes": "保存更改",
        "cancel": "取消",
        "confirm": "确认",
        "delete": "删除",
        "settings": "设置",
        "billing": "账单",
        "invoice": "发票",
        "dashboard": "仪表盘",
        "review": "审核",
        "approve": "批准",
        "export": "导出",
    },
}

_LOCALE_NOTES: dict[str, list[str]] = {
    "es": [
        "Use neutral Latin American Spanish register aligned with product style guide.",
        "Ensure consistent informal 'tú' or formal 'usted' address across onboarding.",
    ],
    "de": [
        "Use formal business 'Sie' pronoun consistently and capitalize nouns.",
        "Watch button/label expansion (+25–40% character length vs English).",
    ],
    "fr": [
        "Include a non-breaking space before double punctuation marks (?, !, :, ;).",
        "Maintain consistent 'vous' register throughout enterprise workflows.",
    ],
    "ja": [
        "Maintain polite です・ます (desu/masu) register in user-facing copy.",
        "Avoid mixing plain だ・である endings with polite UI messages.",
    ],
    "ar": [
        "Wrap embedded LTR placeholders and URLs in Unicode isolate markers (\\u2068...\\u2069).",
        "Verify Modern Standard Arabic phrasing and RTL layout alignment.",
    ],
}


@dataclass
class TranslationSuggestion:
    """Output of local-first LLM translation routing."""

    translated_text: str
    provider_used: str
    tm_match_score: float | None = None
    pii_redacted: bool = False
    pii_redacted_count: int = 0
    pii_redacted_types: list[str] = field(default_factory=list)
    cultural_notes: list[str] = field(default_factory=list)
    glossary_applied: list[str] = field(default_factory=list)


@dataclass
class NuanceAdvice:
    """Output of cultural nuance advisory analysis."""

    provider_used: str
    pii_redacted: bool = False
    pii_redacted_count: int = 0
    pii_redacted_types: list[str] = field(default_factory=list)
    register_assessment: str = ""
    suggestions: list[str] = field(default_factory=list)


class LlmLocalizationRouter:
    """Local-first LLM router supporting mock, Ollama, and PII-guarded Gemini."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _provider_chain(self) -> list[str]:
        chain: list[str] = []
        candidates = [
            self.settings.llm_default_provider,
            *self.settings.fallback_provider_list,
        ]
        for candidate in candidates:
            norm = candidate.strip().lower()
            if norm and norm not in chain:
                chain.append(norm)
        if "mock" not in chain:
            chain.append("mock")
        return chain

    def _applicable_glossary(
        self, target_locale: str, terms: Sequence[GlossaryTerm]
    ) -> list[GlossaryTerm]:
        norm_locale = target_locale.strip().lower()
        applicable: list[GlossaryTerm] = []
        for term in terms:
            loc = term.target_locale
            if loc in (None, "", "*") or (loc and loc.strip().lower() == norm_locale):
                applicable.append(term)
        return applicable

    def _mock_translate(
        self,
        source_text: str,
        target_locale: str,
        glossary_terms: Sequence[GlossaryTerm],
        tm_matches: Sequence[TmMatchResult],
    ) -> TranslationSuggestion:
        lang = target_locale.split("-")[0].lower()
        protected: dict[str, str] = {}
        prot_idx = 0

        def _shield(token: str) -> str:
            nonlocal prot_idx
            key = f"__LOCPROT_{prot_idx}__"
            prot_idx += 1
            protected[key] = token
            return key

        working = _PROTECT_TOKEN_RE.sub(lambda m: _shield(m.group(0)), source_text)

        glossary_applied: list[str] = []
        for term in sorted(glossary_terms, key=lambda t: len(t.source_term), reverse=True):
            flags = 0 if term.case_sensitive else re.IGNORECASE
            pat = re.compile(rf"(?<!\w){re.escape(term.source_term)}(?!\w)", flags)
            if pat.search(working):
                replacement_val = (
                    term.source_term if term.do_not_translate else term.target_term
                )
                if replacement_val:
                    tok = _shield(replacement_val)
                    working = pat.sub(tok, working)
                    glossary_applied.append(f"{term.source_term} -> {replacement_val}")

        lexicon = _PHRASE_LEXICONS.get(lang)
        if lexicon:
            for src_phrase in sorted(lexicon.keys(), key=len, reverse=True):
                pat = re.compile(rf"(?<!\w){re.escape(src_phrase)}(?!\w)", re.IGNORECASE)
                if pat.search(working):
                    working = pat.sub(lexicon[src_phrase], working)
            translated = working
        else:
            translated = f"[{target_locale}] {working}"

        # Restore protected tokens; isolate Latin placeholders inside RTL targets
        is_rtl = lang in {"ar", "he", "fa", "ur"}
        for tok, original in protected.items():
            if is_rtl and (
                original.startswith("{")
                or original.startswith("%")
                or original.startswith("${")
                or original.startswith("http")
            ):
                restored_tok = f"\u2068{original}\u2069"
            else:
                restored_tok = original
            translated = translated.replace(tok, restored_tok)

        notes = list(_LOCALE_NOTES.get(lang, [f"Review tone and conventions for {target_locale}."]))
        top_tm_score = tm_matches[0].similarity_score if tm_matches else None
        if top_tm_score and top_tm_score >= 0.82:
            notes.insert(
                0,
                f"Informed by high-fuzzy TM match ({int(top_tm_score * 100)}%).",
            )

        return TranslationSuggestion(
            translated_text=translated,
            provider_used="mock",
            tm_match_score=top_tm_score,
            cultural_notes=notes,
            glossary_applied=glossary_applied,
        )

    async def _call_ollama_translate(
        self,
        *,
        source_text: str,
        source_locale: str,
        target_locale: str,
        context: str | None,
        glossary_terms: Sequence[GlossaryTerm],
        tm_matches: Sequence[TmMatchResult],
    ) -> TranslationSuggestion:
        glossary_lines = [
            f"- {t.source_term} => {t.source_term if t.do_not_translate else t.target_term}"
            for t in glossary_terms
        ]
        tm_lines = [f"- '{m.source_text}' => '{m.target_text}'" for m in tm_matches[:3]]
        prompt = (
            f"Translate from {source_locale} to {target_locale}. "
            "Preserve all placeholders ({var}, {{var}}, %s, HTML tags) verbatim. "
            "Return JSON with keys 'translated_text' and 'cultural_notes' (list of strings).\n"
            f"Context: {context or 'UI localization'}\n"
            f"Glossary:\n{chr(10).join(glossary_lines) or 'None'}\n"
            f"TM Hints:\n{chr(10).join(tm_lines) or 'None'}\n"
            f"Source: {source_text}"
        )
        payload: dict[str, Any] = {
            "model": self.settings.ollama_default_model,
            "stream": False,
            "format": "json",
            "messages": [{"role": "user", "content": prompt}],
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{self.settings.ollama_base_url.rstrip('/')}/api/chat",
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        raw_content = str(data.get("message", {}).get("content", "")).strip()
        parsed = json.loads(raw_content)
        translated = str(parsed["translated_text"]).strip()
        notes = [str(n) for n in parsed.get("cultural_notes", []) if str(n).strip()]
        return TranslationSuggestion(
            translated_text=translated,
            provider_used="ollama",
            tm_match_score=tm_matches[0].similarity_score if tm_matches else None,
            cultural_notes=notes,
        )

    async def _call_gemini_generate(self, prompt: str) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.gemini_default_model}:generateContent"
        )
        headers = {"x-goog-api-key": self.settings.gemini_api_key}
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()

        candidates = data.get("candidates") or []
        parts = candidates[0]["content"]["parts"]
        return str(parts[0]["text"])

    async def _call_gemini_translate(
        self,
        *,
        source_text: str,
        source_locale: str,
        target_locale: str,
        context: str | None,
        glossary_terms: Sequence[GlossaryTerm],
        tm_matches: Sequence[TmMatchResult],
    ) -> TranslationSuggestion:
        if not self.settings.gemini_api_key.strip():
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        pii_result = (
            redact_pii(source_text)
            if self.settings.llm_redact_pii_for_cloud
            else None
        )
        safe_source = pii_result.redacted_text if pii_result else source_text

        ctx_pii = (
            redact_pii(context)
            if context and self.settings.llm_redact_pii_for_cloud
            else None
        )
        safe_ctx = ctx_pii.redacted_text if ctx_pii else (context or "UI string")

        glossary_lines = [
            f"- {t.source_term} => {t.source_term if t.do_not_translate else t.target_term}"
            for t in glossary_terms
        ]
        prompt = (
            f"Translate from {source_locale} to {target_locale}. "
            "Preserve all placeholders and [PII_*] tokens verbatim. "
            "Return JSON with keys 'translated_text' and 'cultural_notes'.\n"
            f"Context: {safe_ctx}\n"
            f"Glossary: {'; '.join(glossary_lines) or 'None'}\n"
            f"Source: {safe_source}"
        )
        raw_reply = await self._call_gemini_generate(prompt)
        parsed = json.loads(raw_reply)
        translated = str(parsed["translated_text"]).strip()
        if pii_result and pii_result.mapping:
            translated = restore_pii(translated, pii_result.mapping)
        notes = [str(n) for n in parsed.get("cultural_notes", []) if str(n).strip()]

        redacted_count = (pii_result.redacted_count if pii_result else 0) + (
            ctx_pii.redacted_count if ctx_pii else 0
        )
        combined_types = list(
            dict.fromkeys(
                (pii_result.redacted_types if pii_result else [])
                + (ctx_pii.redacted_types if ctx_pii else [])
            )
        )
        return TranslationSuggestion(
            translated_text=translated,
            provider_used="gemini",
            tm_match_score=tm_matches[0].similarity_score if tm_matches else None,
            pii_redacted=redacted_count > 0,
            pii_redacted_count=redacted_count,
            pii_redacted_types=combined_types,
            cultural_notes=notes,
        )

    async def suggest_translation(
        self,
        *,
        source_text: str,
        source_locale: str,
        target_locale: str,
        context: str | None = None,
        glossary_terms: Sequence[GlossaryTerm] = (),
        tm_matches: Sequence[TmMatchResult] = (),
    ) -> TranslationSuggestion:
        """Route translation drafting via TM exact hit, local LLM, guarded cloud, or mock."""
        applicable_glossary = self._applicable_glossary(target_locale, glossary_terms)

        if tm_matches and tm_matches[0].similarity_score >= 0.99:
            exact = tm_matches[0]
            metrics_registry.record_llm_call(provider="tm_exact", task_kind="translate")
            return TranslationSuggestion(
                translated_text=exact.target_text,
                provider_used="tm_exact",
                tm_match_score=exact.similarity_score,
                cultural_notes=["Exact Translation Memory match reused (100%)."],
            )

        result: TranslationSuggestion | None = None
        for provider in self._provider_chain():
            if provider == "mock":
                result = self._mock_translate(
                    source_text, target_locale, applicable_glossary, tm_matches
                )
                break
            if provider == "ollama":
                try:
                    result = await self._call_ollama_translate(
                        source_text=source_text,
                        source_locale=source_locale,
                        target_locale=target_locale,
                        context=context,
                        glossary_terms=applicable_glossary,
                        tm_matches=tm_matches,
                    )
                    break
                except Exception as exc:  # pragma: no cover - network fallback
                    logger.warning("ollama_fallback", error=str(exc))
                    continue
            if provider == "gemini":
                try:
                    result = await self._call_gemini_translate(
                        source_text=source_text,
                        source_locale=source_locale,
                        target_locale=target_locale,
                        context=context,
                        glossary_terms=applicable_glossary,
                        tm_matches=tm_matches,
                    )
                    break
                except Exception as exc:
                    logger.warning("gemini_fallback", error=str(exc))
                    continue

        if result is None:
            result = self._mock_translate(
                source_text, target_locale, applicable_glossary, tm_matches
            )

        metrics_registry.record_llm_call(provider=result.provider_used, task_kind="translate")
        if result.pii_redacted_count > 0:
            metrics_registry.record_pii_redactions(
                result.pii_redacted_types, result.pii_redacted_count
            )
        return result

    async def advise_cultural_nuance(
        self,
        *,
        source_text: str,
        target_text: str,
        source_locale: str,
        target_locale: str,
    ) -> NuanceAdvice:
        """Provide cultural nuance & register guidance via the configured LLM chain."""
        lang = target_locale.split("-")[0].lower()

        for provider in self._provider_chain():
            if provider == "mock":
                notes = list(
                    _LOCALE_NOTES.get(
                        lang,
                        [
                            f"Verify regional idioms, date/currency conventions, and register "
                            f"for {target_locale}."
                        ],
                    )
                )
                return NuanceAdvice(
                    provider_used="mock",
                    register_assessment=(
                        f"Evaluated '{source_locale}' -> '{target_locale}' tone, regional format, "
                        "and idiom naturalness."
                    ),
                    suggestions=notes,
                )

            if provider == "ollama":
                try:
                    prompt = (
                        f"Review localization cultural nuance from {source_locale} to "
                        f"{target_locale}. Return JSON with 'register_assessment' (string) "
                        "and 'suggestions' (list of strings).\n"
                        f"Source: {source_text}\nTarget: {target_text}"
                    )
                    payload: dict[str, Any] = {
                        "model": self.settings.ollama_default_model,
                        "stream": False,
                        "format": "json",
                        "messages": [{"role": "user", "content": prompt}],
                    }
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        resp = await client.post(
                            f"{self.settings.ollama_base_url.rstrip('/')}/api/chat",
                            json=payload,
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    parsed = json.loads(data["message"]["content"])
                    return NuanceAdvice(
                        provider_used="ollama",
                        register_assessment=str(parsed.get("register_assessment", "")),
                        suggestions=[str(s) for s in parsed.get("suggestions", [])],
                    )
                except Exception as exc:  # pragma: no cover
                    logger.warning("ollama_nuance_fallback", error=str(exc))
                    continue

            if provider == "gemini":
                if not self.settings.gemini_api_key.strip():
                    continue
                try:
                    src_pii = (
                        redact_pii(source_text)
                        if self.settings.llm_redact_pii_for_cloud
                        else None
                    )
                    tgt_pii = (
                        redact_pii(target_text)
                        if self.settings.llm_redact_pii_for_cloud
                        else None
                    )
                    safe_src = src_pii.redacted_text if src_pii else source_text
                    safe_tgt = tgt_pii.redacted_text if tgt_pii else target_text
                    prompt = (
                        f"Review localization cultural nuance from {source_locale} to "
                        f"{target_locale}. Return JSON with 'register_assessment' and "
                        "'suggestions'.\n"
                        f"Source: {safe_src}\nTarget: {safe_tgt}"
                    )
                    raw_reply = await self._call_gemini_generate(prompt)
                    parsed = json.loads(raw_reply)
                    count = (src_pii.redacted_count if src_pii else 0) + (
                        tgt_pii.redacted_count if tgt_pii else 0
                    )
                    types = list(
                        dict.fromkeys(
                            (src_pii.redacted_types if src_pii else [])
                            + (tgt_pii.redacted_types if tgt_pii else [])
                        )
                    )
                    return NuanceAdvice(
                        provider_used="gemini",
                        pii_redacted=count > 0,
                        pii_redacted_count=count,
                        pii_redacted_types=types,
                        register_assessment=str(parsed.get("register_assessment", "")),
                        suggestions=[str(s) for s in parsed.get("suggestions", [])],
                    )
                except Exception as exc:
                    logger.warning("gemini_nuance_fallback", error=str(exc))
                    continue

        return NuanceAdvice(
            provider_used="mock",
            register_assessment=f"Evaluated cultural fit for {target_locale}.",
            suggestions=_LOCALE_NOTES.get(lang, []),
        )
