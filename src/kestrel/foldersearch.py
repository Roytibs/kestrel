"""Kestrel — the filter field of a folder tab: simple filter, recursive name search and search
in contents, run in a thread with results streamed into the results list (FolderView mixin)."""
from __future__ import annotations

import datetime as _dt
import os
import threading
import time

from PySide6.QtCore import QItemSelectionModel, Qt, Slot

from .core import content_search, human_size
from .i18n import LANG, date_strftime, tr, tr_n
from .look import icon_for
from .views import LINE_ROLE, ResultItem


class FolderSearchMixin:
    """Filter and search of FolderView (see folderview.py)."""

    # ----- filtre (simple et récursif)
    def _rec_toggled(self, on):
        """Recursive filter on/off (off also ends a search in contents)."""
        if not on and self.b_content.isChecked():
            self.b_content.blockSignals(True)
            self.b_content.setChecked(False)
            self.b_content.blockSignals(False)
            self._content_mode_changed()
        self._filter_changed(self.filter.text())

    def _content_toggled(self, on):
        """Search in file contents on/off; it searches the subfolders too."""
        self._content_mode_changed()
        if on and not self.b_rec.isChecked():
            self.b_rec.setChecked(True)   # starts the search through _rec_toggled
            return
        self._filter_changed(self.filter.text())

    def _content_mode_changed(self):
        on = self.b_content.isChecked()
        self.results.setColumnHidden(4, not on)
        self.filter.setPlaceholderText(tr("Texte à chercher dans les fichiers…") if on else "")
        if not on:
            self._update_counts()

    def _filter_changed(self, text):
        """Apply the filter: fuzzy in-folder filter, or a delayed recursive search."""
        if self.b_rec.isChecked() and text.strip():
            self.proxy.set_pattern("")
            self._search_timer.setInterval(450 if self.b_content.isChecked() else 220)
            self._search_timer.start()
            self.results.viewport().update()   # results shown meanwhile: re-highlight the letters
            return
        self._search_token += 1
        self._show_results(False)
        self.proxy.set_pattern(text)
        # The letters in blue depend on the text: repaint even when the same rows stay shown
        # (typing "f" then "fa" keeps the same files, and nothing else would repaint them).
        self.tree.clear_row_cache()
        for view in self.folder_views:
            view.viewport().update()
        self.proxy.sort(self.tree.header().sortIndicatorSection(), self.tree.header().sortIndicatorOrder())
        # the highlighted row and the one Enter opens must be the same: keep the current row if
        # it still matches, else the first match becomes current and selected
        v = self.view()
        cur = v.currentIndex()
        if not (cur.isValid() and cur.parent() == v.rootIndex()):
            first = self.proxy.index(0, 0, v.rootIndex())
            if first.isValid():
                v.selectionModel().setCurrentIndex(
                    first, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self._update_counts()

    def _show_results(self, on: bool):
        """Switch between the recursive results list and the folder view."""
        self._results_on = on
        if on:
            self.stack.setCurrentWidget(self.results)
        else:
            if self.results.topLevelItemCount() or getattr(self, "_search_toast", False):
                self.toast_lbl.hide()
            self.results.clear()
            self.stack.setCurrentIndex(self.MODE_WIDGET[self.mode_of(self.level)])

    def _start_search(self):
        """Start a recursive name (or contents) search in a background thread."""
        if self.b_content.isChecked():
            query = self.filter.text().strip()
            if len(query) < 2:
                # too short to search: the previous query's results must not stay shown
                self._search_token += 1
                self.results.clear()
                return
        else:
            query = self.filter.text().strip().lower()
            if not query:
                return
        self._search_token += 1
        token = self._search_token
        self.results.clear()
        self._found_lines = 0
        # a search in contents lists each file with its matching lines under it
        self.results.setRootIsDecorated(self.b_content.isChecked())
        self._show_results(True)
        show_hidden = self.settings.value("showHidden", False, bool)
        if self.b_content.isChecked():
            self.toast(tr("Recherche dans le contenu des fichiers…"), 60000, search=True)
            target, args = content_search, (token, self.current, query, show_hidden,
                                            lambda: token != self._search_token, self._bridge.found.emit)
        else:
            self.toast(tr("Recherche dans les sous-dossiers…"), 60000, search=True)
            target, args = self._search_worker, (token, self.current, query.split(), show_hidden)
        threading.Thread(target=target, args=args, daemon=True).start()

    def _search_worker(self, token, root, tokens, show_hidden):
        """Walk the tree matching name tokens and emit results in batches (thread)."""
        batch, total, scanned = [], 0, 0
        deadline = time.monotonic() + 10
        last = time.monotonic()
        for d, dirs, files in os.walk(root):
            if token != self._search_token:
                return
            time.sleep(0)
            if not show_hidden:
                dirs[:] = [x for x in dirs if not x.startswith(".")]
            for name, is_dir in [(x, True) for x in dirs] + [(x, False) for x in files]:
                scanned += 1
                if not show_hidden and name.startswith("."):
                    continue
                ln = name.lower()
                if all(t in ln for t in tokens):
                    p = os.path.join(d, name)
                    try:
                        st = os.lstat(p)
                        size, mtime = st.st_size, st.st_mtime
                    except OSError:
                        size, mtime = 0, 0
                    batch.append((p, is_dir, size, mtime))
                    total += 1
            now = time.monotonic()
            if batch and now - last > 0.25:
                self._bridge.found.emit(token, batch, False, scanned)
                batch, last = [], now
            if total >= 5000 or scanned > 400_000 or now > deadline:
                break
        self._bridge.found.emit(token, batch, True, scanned)

    @Slot(int, list, bool, int)
    def _search_found(self, token, batch, done, scanned):
        """Add a batch of search results, ignoring stale searches."""
        if token != self._search_token:
            return
        self.results.setSortingEnabled(False)
        for p, is_dir, size, mtime, *rest in batch:
            hits = rest[0] if rest else []
            rel = os.path.relpath(os.path.dirname(p), self.current)
            summary = tr_n(len(hits), "{n} ligne", "{n} lignes") if hits else ""
            it = ResultItem([os.path.basename(p), "" if rel == "." else rel,
                                  "" if is_dir else human_size(size),
                                  _dt.datetime.fromtimestamp(mtime).strftime(date_strftime()) if mtime else "",
                                  summary])
            if hits:
                self._found_lines += len(hits)
                it.setToolTip(4, tr("Ligne {n} : {line}", n=hits[0][0], line=hits[0][1]) if len(hits) == 1
                              else tr("{n} lignes contiennent ce texte", n=len(hits)))
                it.setTextAlignment(4, int(Qt.AlignRight | Qt.AlignVCenter))
                for n, text in hits:
                    child = ResultItem([text])
                    child.setData(0, Qt.UserRole, p)
                    child.setData(0, LINE_ROLE, n)
                    child.setToolTip(0, tr("Ligne {n} : {line}", n=n, line=text))
                    it.addChild(child)
                    child.setFirstColumnSpanned(True)
            it.setIcon(0, icon_for(p, is_dir))
            it.setData(0, Qt.UserRole, p)
            it.setData(1, Qt.UserRole, is_dir)
            it.setData(2, Qt.UserRole, -1 if is_dir else size)
            it.setData(3, Qt.UserRole, mtime)
            it.dim_columns = (1, 2, 3, 4)
            it.setTextAlignment(2, int(Qt.AlignRight | Qt.AlignVCenter))
            self.results.addTopLevelItem(it)
            if hits:
                for i in range(it.childCount()):
                    it.child(i).setFirstColumnSpanned(True)
                it.setExpanded(True)
        self.results.setSortingEnabled(True)
        n = self.results.topLevelItemCount()
        if self.results.currentItem() is None and n:
            self.results.setCurrentItem(self.results.topLevelItem(0), 0, QItemSelectionModel.NoUpdate)
        if done and self.b_content.isChecked():
            k = self._found_lines
            if n:
                msg = tr_n(n, "{n} fichier contient ce texte ({lines})", "{n} fichiers contiennent ce texte ({lines})",
                           lines=tr_n(k, "{n} ligne", "{n} lignes"))
            else:
                msg = tr_n(n, "{n} fichier contient ce texte", "{n} fichiers contiennent ce texte")
            self.toast(msg, 6000, search=True)
        elif done:
            self.toast(tr_n(n, "{n} résultat dans les sous-dossiers ({scanned} éléments parcourus)",
                            "{n} résultats dans les sous-dossiers ({scanned} éléments parcourus)",
                            scanned=f"{scanned:,}".replace(",", " " if LANG == "fr" else ",")), 6000, search=True)
        self._sel_changed()
