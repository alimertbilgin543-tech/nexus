from __future__ import annotations

import html
import json
import re
import uuid
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import (
    QColor,
    QImage,
    QImageReader,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
)

from nexus.core.edition import is_text_beta
from nexus.core.labels import has_attachment_label
from nexus.markdown import code_blocks
from nexus.tools.python import MAX_PREVIEW_IMAGE_BYTES, PREVIEW_MARKER, PREVIEW_ROOT
from nexus.ui.i18n import ui


class TranscriptView:
    @staticmethod
    def _markdown_safe(text: str) -> str:
        # QTextDocument'ın Markdown görüntüleyicisine ham HTML geçirilmesini önle.
        return html.escape(text, quote=False)

    def _render_chat(self, *, preserve_scroll: bool = False) -> None:
        """Sohbeti güvenli Markdown olarak çizer; kod bloklarına kopyalama bağlantısı ekler."""
        if self._display_conversation_id:
            self._stream_pending_by_conv.pop(self._display_conversation_id, None)
        blocks: list[str] = []
        replacements: list[tuple[str, str]] = []
        image_resources: dict[str, QImage] = {}
        user_messages: dict[str, str] = {}
        scrollbar = self._chat.verticalScrollBar()
        previous_scroll = scrollbar.value()
        keep_position = preserve_scroll and scrollbar.maximum() - previous_scroll > 24
        self._answer_copy_payloads.clear()
        self._code_copy_payloads.clear()
        self._code_language_payloads.clear()
        visible_messages = [
            message for message in self._display_messages
            if message.get("role") in {"user", "assistant", "tool", "thinking"}
        ]
        entries: list[tuple[str, str]] = []
        for button in self._conversation_actions:
            button.setVisible(bool(visible_messages))
        self._page_title.setVisible(bool(visible_messages))
        self._welcome.setVisible(not visible_messages)
        self._reading_area.setVisible(bool(visible_messages))
        if not visible_messages:
            self._reading_area.update_entries(self._display_conversation_id, [])
            self._chat.clear()
            self._chat_search_matches.clear()
            self._chat_search_index = -1
            self._chat.setExtraSelections([])
            if hasattr(self, "_chat_search_count"):
                self._chat_search_count.setText("Eşleşme yok" if self._chat_search_input.text() else "0 / 0")
            self._context_budget_timer.start()
            return

        last_user_index = next(
            (index for index in range(len(visible_messages) - 1, -1, -1)
             if visible_messages[index].get("role") == "user"),
            None,
        )
        last_answer_index = next(
            (
                index for index in range(len(visible_messages) - 1, -1, -1)
                if visible_messages[index].get("role") == "assistant"
                and str(visible_messages[index].get("content", "")).strip()
                and last_user_index is not None and index > last_user_index
            ),
            None,
        )
        latest_user_text = (
            str(visible_messages[last_user_index].get("content", ""))
            if last_user_index is not None else ""
        )
        worker_running = bool(
            (self._worker and self._worker.isRunning())
            or (self._listen_worker and self._listen_worker.isRunning())
            or (self._summary_worker and self._summary_worker.isRunning())
            or (self._undo_worker and self._undo_worker.isRunning())
        )
        can_regenerate = (
            last_answer_index is not None
            and not has_attachment_label(latest_user_text)
            and not worker_running
        )

        palette = self._active_palette

        def action(name: str, label: str) -> str:
            return (f'<a href="nexus-{name}:latest" style="color:{palette["muted"]}; '
                    f'text-decoration:none; font-size:9pt;">{ui(label)}</a>')

        for message_index, message in enumerate(visible_messages):
            role = message.get("role", "")
            raw_content = str(message.get("content", ""))
            if role == "thinking":
                blocks.append(ui("> **Düşünce · Durduruldu**\n> ") +
                              self._markdown_safe(raw_content).replace("\n", "\n> "))
                continue
            if role == "tool":
                python_result = self._python_result_markdown(
                    raw_content, replacements, image_resources, entries,
                )
                if raw_content.strip() and python_result is None:
                    entries.append((ui("Araçlar") + " · " + raw_content.splitlines()[0][:45], ui(raw_content)))
                if python_result is not None:
                    blocks.append(python_result)
                else:
                    token = f"NEXUS_TOOL_{uuid.uuid4().hex}"
                    blocks.append(token)
                    activity = html.escape(ui(raw_content)).replace("\n", "<br>")
                    replacements.append((token, (
                        f'<table cellspacing="0" cellpadding="8" bgcolor="{palette["panel"]}">'
                        f'<tr><td style="border-left:3px solid {palette["mark"]}; '
                        f'color:{palette["muted"]}; font-size:10pt">{activity}</td></tr></table>'
                    )))
                continue

            if role == "user":
                user_token = f"NEXUS_USER_{uuid.uuid4().hex}"
                blocks.append(user_token)
                replacements.append((user_token, ""))

            content_parts: list[str] = []
            last_end = 0
            for block_data in code_blocks(raw_content):
                content_parts.append(self._markdown_safe(raw_content[last_end:block_data.start]))
                token = f"NEXUS_CODE_COPY_{uuid.uuid4().hex}"
                language = block_data.language or "Kod"
                code = block_data.code
                if role == "assistant":
                    entries.append((f"{language}  ·  {ui('Kod bloğu')} {len(self._code_copy_payloads) + 1}", code))
                self._code_copy_payloads[token] = code
                self._code_language_payloads[token] = language
                content_parts.append(f"\n\n{token}\n\n")
                replacements.append((token, self._code_copy_html(token, language, code)))
                last_end = block_data.end
            content_parts.append(self._markdown_safe(raw_content[last_end:]))
            content = "".join(content_parts)
            if role == "user":
                user_messages[user_token] = re.sub(r"(?<!\n)\n(?!\n)", "  \n", content)
                if not worker_running and message_index == last_user_index and not has_attachment_label(raw_content):
                    token = f"NEXUS_EDIT_{uuid.uuid4().hex}"
                    blocks.append(token)
                    replacements.append((token, action("edit", "Düzenle ve tekrar gönder")))
            elif role == "assistant":
                if not content:
                    # Retain a normal body paragraph as the destination of the first streamed chunk.
                    token = f"NEXUS_STREAM_{uuid.uuid4().hex}"
                    blocks.append(f"### Nexus\n\n{token}")
                    replacements.append((token, ""))
                else:
                    blocks.append(f"### Nexus\n\n{content}")
                if raw_content.strip() and not (
                    self._display_conversation_id in self._inflight_response
                    and message_index == len(visible_messages) - 1
                ):
                    token = f"NEXUS_ACTIONS_{uuid.uuid4().hex}"
                    self._answer_copy_payloads[token] = raw_content
                    links = [
                        f'<a href="nexus-copy:{token}" style="color:{palette["muted"]}; '
                        f'text-decoration:none; font-size:9pt;">{ui("Yanıtı kopyala")}</a>'
                    ]
                    if can_regenerate and message_index == last_answer_index:
                        links.append(action("regenerate", "Yeniden üret"))
                        if not is_text_beta():
                            links.append(action("speak", "Sesli oku"))
                    blocks.append(token)
                    replacements.append((token, " &nbsp; · &nbsp; ".join(links)))
        self._reading_area.update_entries(self._display_conversation_id, entries)
        document = self._chat.document()
        # Her biçim değişikliğinde belgenin tamamını tekrar yerleştirme.
        layout_enabled = document.isLayoutEnabled()
        document.setLayoutEnabled(False)
        try:
            self._chat.setMarkdown("\n\n".join(blocks))
            self._format_transcript(document, replacements, image_resources, user_messages)
            self._chat.fit_user_messages()
        finally:
            document.setLayoutEnabled(layout_enabled)
        if keep_position:
            scrollbar.setValue(previous_scroll)
        else:
            cursor = self._chat.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self._chat.setTextCursor(cursor)
            self._chat.ensureCursorVisible()
        if hasattr(self, "_chat_search_panel") and self._chat_search_panel.isVisible():
            self._refresh_chat_search(preserve_index=True)
        self._context_budget_timer.start()

    def _format_transcript(
        self, document: QTextDocument, replacements: list[tuple[str, str]],
        image_resources: dict[str, QImage], user_messages: dict[str, str],
    ) -> None:
        palette = self._active_palette
        block = document.begin()
        while block.isValid():
            cursor = QTextCursor(block)
            fmt = cursor.blockFormat()
            label = fmt.headingLevel() == 3 and block.text() == "Nexus"
            if label:
                fmt.setTopMargin(22)
                fmt.setBottomMargin(9)
            else:
                fmt.setLineHeight(138, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
                fmt.setBottomMargin(10)
            if fmt.indent() or block.text().startswith("Düşünce ·"):
                fmt.setBackground(QColor(palette["panel"]))
            elif block.text().startswith("NEXUS_EDIT_"):
                fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
                fmt.setRightMargin(6)
                fmt.setTopMargin(4)
            elif block.text() in user_messages:
                fmt.setTopMargin(12)
                fmt.setBottomMargin(0)
                fmt.setLineHeight(1, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
            cursor.setBlockFormat(fmt)
            if label:
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                style = cursor.charFormat()
                style.setFontFamilies([self._chat.font().family()])
                style.setFontPointSize(12)
                style.setFontLetterSpacing(103)
                style.setProperty(style.Property.FontSizeAdjustment, 0)
                style.setFontWeight(600)
                style.setForeground(QColor(palette["accent"]))
                cursor.mergeCharFormat(style)
            block = block.next()
        # Yer tutucular metin sırasındadır. Her seferinde baştan tarama.
        position = 0
        for token, code_html in replacements:
            cursor = document.find(token, position)
            if cursor.isNull():
                continue
            if token in user_messages:
                position = cursor.selectionStart()
                self._chat.insert_user_message(cursor, user_messages[token])
                continue
            image = image_resources.get(token)
            if image is not None:
                document.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    QUrl(f"nexus-python:{token}"), image,
                )
            if code_html:
                cursor.insertHtml(code_html)
            else:
                cursor.removeSelectedText()
            position = cursor.position()

    def _python_result_markdown(
        self,
        raw_content: str,
        replacements: list[tuple[str, str]],
        image_resources: dict[str, QImage],
        entries: list[tuple[str, str]],
    ) -> str | None:
        if not raw_content.startswith(PREVIEW_MARKER):
            return None
        try:
            payload = json.loads(raw_content[len(PREVIEW_MARKER):])
        except json.JSONDecodeError:
            return "> Python sonucu okunamadı."
        if not isinstance(payload, dict):
            return "> Python sonucu okunamadı."
        if payload.get("cancelled"):
            lines = ["### Python çalıştırması durduruldu"]
        elif payload.get("timed_out"):
            lines = ["### Python çalıştırma zaman aşımına uğradı (15 sn)"]
        elif str(payload.get("exit_code", 1)) == "0":
            lines = ["### Python çalıştırma sonucu · tamamlandı"]
        else:
            lines = [f"### Python çalıştırma sonucu · çıkış {payload.get('exit_code')}"]
        for key in ("stdout", "stderr"):
            text = str(payload.get(key, ""))[:8_000]
            if text:
                entries.append((f"Python · {key}", text))
                lines.extend((f"**{key}**", "```text", self._markdown_safe(text), "```"))
        raw_images = payload.get("preview_images", [])
        if isinstance(raw_images, list):
            for path in raw_images[:4]:
                image = self._load_python_preview_image(str(path))
                if image is None:
                    continue
                token = f"NEXUS_PYTHON_IMAGE_{uuid.uuid4().hex}"
                image_resources[token] = image
                width = min(max(1, image.width()), 680)
                replacements.append((
                    token,
                    f'<p><img src="nexus-python:{token}" width="{width}" /></p>',
                ))
                lines.extend(("", token))
        return "\n\n".join(lines)

    @staticmethod
    def _load_python_preview_image(path: str) -> QImage | None:
        try:
            target = Path(path).resolve(strict=True)
            preview_root = PREVIEW_ROOT.resolve(strict=True)
            target.relative_to(preview_root)
            if target.suffix.casefold() not in {".png", ".jpg", ".jpeg"}:
                return None
            if not target.is_file() or target.stat().st_size > MAX_PREVIEW_IMAGE_BYTES:
                return None
        except (OSError, ValueError):
            return None
        reader = QImageReader(str(target))
        reader.setAutoTransform(True)
        image_size = reader.size()
        if (
            not image_size.isValid() or image_size.width() > 10_000
            or image_size.height() > 10_000 or image_size.width() * image_size.height() > 40_000_000
        ):
            return None
        reader.setScaledSize(image_size.scaled(
            QSize(680, 520), Qt.AspectRatioMode.KeepAspectRatio,
        ))
        image = reader.read()
        return image if not image.isNull() else None

    def _code_copy_html(self, token: str, language: str, code: str) -> str:
        palette = self._active_palette
        preview_link = ""
        if language.casefold() in {"html", "htm", "css", "js", "javascript", "ts", "typescript", "svg", "mermaid", "mmd"}:
            preview_link = (
                f'<a href="nexus-preview:{token}" style="color:{palette["accent"]}; '
                f'text-decoration:none; font-size:9pt;">{ui("Önizle")}</a> '
            )
        return (
            f'<table width="100%" cellspacing="0" cellpadding="11" '
            f'style="background:{palette["code"]}; margin-top:9px; margin-bottom:14px;">'
            f'<tr bgcolor="{palette["surface"]}"><td width="25%"><span style="color:{palette["mark"]}; '
            f'font-family:Consolas; font-size:10pt;">{html.escape(language[:26])}</span></td>'
            f'<td align="right">{preview_link}<a href="nexus-copy:{token}" '
            f'style="color:{palette["accent"]}; text-decoration:none; font-size:9pt;">{ui("Kopyala")}</a> &nbsp; · &nbsp; '
            f'<a href="nexus-save-code:{token}" style="color:{palette["accent"]}; text-decoration:none; '
            f'font-size:9pt;">{ui("Dosyaya kaydet")}</a></td></tr>'
            f'<tr><td colspan="2"><pre style="white-space:pre-wrap; color:{palette["text"]}; '
            f'font-family:Consolas, Courier New, monospace;">{html.escape(code)}</pre></td></tr></table>'
        )
