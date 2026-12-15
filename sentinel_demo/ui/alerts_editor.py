"""Éditeur des alertes : alertes par défaut (réglables) et alertes personnalisées, en général ou pour une caméra.

Fenêtre non bloquante, sur le modèle de l'éditeur des zones : la vidéo continue d'être analysée pendant l'édition.

- Portée « Général » : réglages des alertes par défaut pour toutes les caméras, et règles personnalisées appliquées à
  toutes les caméras (une règle liée à une zone ne s'applique qu'aux caméras qui ont une zone de ce nom).
- Portée d'une caméra : chaque alerte par défaut hérite des réglages généraux ou les remplace ; les règles
  personnalisées de la caméra s'ajoutent aux règles générales.

« Appliquer » met les changements en service sans fermer ; « Enregistrer » applique et ferme.
"""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QStackedWidget, QTimeEdit, QVBoxLayout, QWidget)

from ..analytics.alerts import (DECLENCHEURS, DEFAUTS, GRAVITES_NOMS, JOURS, SENS_REGLE, AlertRule,
                                defaut_reglages)

ROLE = Qt.ItemDataRole.UserRole


class AlertsEditor(QDialog):
    def __init__(self, core, parent=None, url: str = ""):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle("Alertes — par défaut et personnalisées")
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(940, 640)
        self.data = core.alert_store.data()
        self.dirty = False
        self._loading = False
        self._sel = None                                   # ("defaut", type) | ("regle", index)

        lay = QVBoxLayout(self)
        haut = QHBoxLayout()
        haut.addWidget(QLabel("<b>Portée :</b>"))
        self.scope = QComboBox()
        self.scope.setToolTip("Général : toutes les caméras. Une caméra : ses réglages propres, qui s'ajoutent aux "
                              "règles générales ou remplacent les réglages généraux des alertes par défaut.")
        haut.addWidget(self.scope, 1)
        lay.addLayout(haut)
        self.scope_note = QLabel()
        self.scope_note.setObjectName("muted")
        self.scope_note.setWordWrap(True)
        lay.addWidget(self.scope_note)

        sp = QSplitter(Qt.Orientation.Horizontal)
        gauche = QWidget()
        vg = QVBoxLayout(gauche)
        vg.setContentsMargins(0, 0, 0, 0)
        self.liste = QListWidget()
        self.liste.currentItemChanged.connect(self._on_select)
        vg.addWidget(self.liste, 1)
        bh = QHBoxLayout()
        self.b_new = QPushButton("+  Nouvelle alerte")
        self.b_new.setObjectName("primary")
        self.b_dup = QPushButton("Dupliquer")
        self.b_del = QPushButton("Supprimer")
        self.b_del.setObjectName("danger")
        for b in (self.b_new, self.b_dup, self.b_del):
            bh.addWidget(b)
        vg.addLayout(bh)
        self.b_new.clicked.connect(self._new_rule)
        self.b_dup.clicked.connect(self._dup_rule)
        self.b_del.clicked.connect(self._del_rule)
        sp.addWidget(gauche)

        self.pages = QStackedWidget()
        vide = QLabel("Choisissez une alerte dans la liste, ou créez une alerte personnalisée.")
        vide.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vide.setWordWrap(True)
        self.pages.addWidget(vide)
        self.pages.addWidget(self._page_defaut())
        self.pages.addWidget(self._page_regle())
        sp.addWidget(self.pages)
        sp.setSizes([330, 610])
        lay.addWidget(sp, 1)

        bas = QHBoxLayout()
        self.note = QLabel("")
        self.note.setObjectName("muted")
        bas.addWidget(self.note, 1)
        self.b_cancel = QPushButton("Fermer")
        self.b_apply = QPushButton("Appliquer")
        self.b_save = QPushButton("Enregistrer et fermer")
        self.b_save.setObjectName("primary")
        for b in (self.b_cancel, self.b_apply, self.b_save):
            bas.addWidget(b)
        lay.addLayout(bas)
        self.b_cancel.clicked.connect(self.close)
        self.b_apply.clicked.connect(self.apply)
        self.b_save.clicked.connect(lambda: (self.apply(), self.close()))

        self._fill_scopes(url)
        self.scope.currentIndexChanged.connect(self._on_scope)
        self._on_scope()

    # ================================================================== pages
    def _page_defaut(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.d_titre = QLabel()
        self.d_titre.setObjectName("rowTitle")
        f.addRow(self.d_titre)
        self.d_desc = QLabel()
        self.d_desc.setWordWrap(True)
        self.d_desc.setObjectName("muted")
        f.addRow(self.d_desc)
        self.d_herite = QCheckBox("Utiliser les réglages généraux pour cette caméra")
        f.addRow(self.d_herite)
        self.d_active = QCheckBox("Alerte active")
        self.d_popup = QCheckBox("Fenêtre d'alerte sur la vidéo")
        self.d_son = QCheckBox("Son")
        for c in (self.d_active, self.d_popup, self.d_son):
            f.addRow(c)
        self.d_grav = QComboBox()
        for k, v in GRAVITES_NOMS.items():
            self.d_grav.addItem(v if k else "Automatique (selon le type et l'intensité)", k)
        f.addRow("Gravité :", self.d_grav)
        self.d_seuil = QDoubleSpinBox()
        self.d_seuil.setRange(1, 100000)
        self.d_seuil.setDecimals(0)
        self.d_seuil_lab = QLabel("Seuil :")
        f.addRow(self.d_seuil_lab, self.d_seuil)
        for c in (self.d_active, self.d_popup, self.d_son, self.d_herite):
            c.toggled.connect(self._defaut_changed)
        self.d_grav.currentIndexChanged.connect(self._defaut_changed)
        self.d_seuil.valueChanged.connect(self._defaut_changed)
        return w

    def _page_regle(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.r_nom = QLineEdit()
        f.addRow("Nom :", self.r_nom)
        self.r_active = QCheckBox("Alerte active")
        f.addRow(self.r_active)
        self.r_decl = QComboBox()
        for k, (nom, _d, _u) in DECLENCHEURS.items():
            self.r_decl.addItem(nom, k)
        f.addRow("Condition :", self.r_decl)
        self.r_decl_desc = QLabel()
        self.r_decl_desc.setObjectName("muted")
        self.r_decl_desc.setWordWrap(True)
        f.addRow(self.r_decl_desc)
        cl = QHBoxLayout()
        self.r_pers = QCheckBox("Personnes")
        self.r_veh = QCheckBox("Véhicules")
        cl.addWidget(self.r_pers)
        cl.addWidget(self.r_veh)
        cl.addStretch(1)
        f.addRow("Objets :", cl)
        self.r_zone = QComboBox()
        self.r_zone.setEditable(True)
        self.r_zone.setToolTip("Zone dessinée dans l'éditeur des zones (par son nom), ou toute l'image")
        f.addRow("Où :", self.r_zone)
        self.r_ligne = QComboBox()
        self.r_ligne.setEditable(True)
        self.r_ligne_lab = QLabel("Ligne :")
        f.addRow(self.r_ligne_lab, self.r_ligne)
        self.r_sens = QComboBox()
        for k, v in SENS_REGLE.items():
            self.r_sens.addItem(v, k)
        self.r_sens_lab = QLabel("Sens :")
        f.addRow(self.r_sens_lab, self.r_sens)
        self.r_seuil = QDoubleSpinBox()
        self.r_seuil.setRange(0, 100000)
        self.r_seuil.setDecimals(0)
        self.r_seuil_lab = QLabel("Seuil :")
        f.addRow(self.r_seuil_lab, self.r_seuil)
        self.r_delai = QDoubleSpinBox()
        self.r_delai.setRange(1, 86400)
        self.r_delai.setDecimals(0)
        self.r_delai.setSuffix(" s")
        self.r_delai_lab = QLabel("Rappel au plus toutes les :")
        f.addRow(self.r_delai_lab, self.r_delai)
        hh = QHBoxLayout()
        self.r_h1 = QTimeEdit()
        self.r_h2 = QTimeEdit()
        for t in (self.r_h1, self.r_h2):
            t.setDisplayFormat("HH:mm")
        hh.addWidget(QLabel("de"))
        hh.addWidget(self.r_h1)
        hh.addWidget(QLabel("à"))
        hh.addWidget(self.r_h2)
        hh.addWidget(QLabel("(heures égales = toute la journée)"))
        hh.addStretch(1)
        f.addRow("Plage horaire :", hh)
        jl = QHBoxLayout()
        self.r_jours = []
        for j in JOURS:
            c = QCheckBox(j)
            self.r_jours.append(c)
            jl.addWidget(c)
        jl.addStretch(1)
        f.addRow("Jours :", jl)
        self.r_grav = QComboBox()
        for k in (1, 2, 3):
            self.r_grav.addItem(GRAVITES_NOMS[k], k)
        f.addRow("Gravité :", self.r_grav)
        self.r_popup = QCheckBox("Fenêtre d'alerte sur la vidéo")
        self.r_son = QCheckBox("Son")
        f.addRow(self.r_popup)
        f.addRow(self.r_son)
        self.r_resume = QLabel()
        self.r_resume.setWordWrap(True)
        f.addRow("Résumé :", self.r_resume)
        self.r_nom.textEdited.connect(self._regle_changed)
        for c in [self.r_active, self.r_pers, self.r_veh, self.r_popup, self.r_son] + self.r_jours:
            c.toggled.connect(self._regle_changed)
        for c in (self.r_decl, self.r_sens, self.r_grav):
            c.currentIndexChanged.connect(self._regle_changed)
        for c in (self.r_zone, self.r_ligne):
            c.currentTextChanged.connect(self._regle_changed)
        for c in (self.r_seuil, self.r_delai):
            c.valueChanged.connect(self._regle_changed)
        for c in (self.r_h1, self.r_h2):
            c.timeChanged.connect(self._regle_changed)
        return w

    # ================================================================== portée
    def _fill_scopes(self, url: str) -> None:
        self.scope.addItem("Général — toutes les caméras", "")
        vus = set()
        for rt in self.core.sources.values():
            if rt.spec.url not in vus:
                vus.add(rt.spec.url)
                self.scope.addItem(f"Caméra : {rt.spec.name}", rt.spec.url)
        for u, c in self.data.get("cameras", {}).items():
            if u not in vus:
                vus.add(u)
                self.scope.addItem(f"Caméra (fermée) : {c.get('nom') or u}", u)
        i = self.scope.findData(url)
        self.scope.setCurrentIndex(max(0, i))

    @property
    def url(self) -> str:
        return self.scope.currentData() or ""

    def _cam(self, create: bool = False) -> dict | None:
        cams = self.data.setdefault("cameras", {})
        if self.url not in cams and create:
            nom = next((rt.spec.name for rt in self.core.sources.values() if rt.spec.url == self.url), "")
            cams[self.url] = {"nom": nom, "defauts": {}, "regles": []}
        return cams.get(self.url)

    def _regles(self, create: bool = False) -> list:
        if not self.url:
            return self.data["general"]["regles"]
        cam = self._cam(create)
        return cam["regles"] if cam is not None else []

    def _on_scope(self) -> None:
        if self.url:
            n = len(self.data["general"]["regles"])
            self.scope_note.setText(
                "Réglages propres à cette caméra. Les alertes par défaut héritent des réglages généraux tant que la "
                f"case « Utiliser les réglages généraux » est cochée. {n} alerte(s) personnalisée(s) générale(s) "
                "s'appliquent aussi à cette caméra.")
        else:
            self.scope_note.setText(
                "Réglages appliqués à toutes les caméras. Une alerte personnalisée liée à une zone ne concerne que les "
                "caméras qui ont une zone de ce nom.")
        self._fill_zone_names()
        self._fill_list()

    def _fill_zone_names(self) -> None:
        zs, ls = set(), set()
        store = self.core.zone_store
        urls = [self.url] if self.url else list(getattr(store, "_data", {}).keys())
        for u in urls:
            try:
                sz = store.get(u)
            except Exception:
                continue
            zs.update(z.name for z in sz.zones if z.kind != "roi")
            ls.update(l.name for l in sz.lines)
        self._zones, self._lignes = sorted(zs), sorted(ls)

    def _fill_list(self, select=None) -> None:
        self._loading = True
        self.liste.clear()

        def entete(txt: str) -> None:
            it = QListWidgetItem(txt)
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            self.liste.addItem(it)

        entete("Alertes par défaut")
        for k, (nom, *_r) in DEFAUTS.items():
            d = self._defaut_effectif(k)
            propre = bool(self.url and (self._cam() or {}).get("defauts", {}).get(k))
            etat = "" if d.get("active", True) else "  (désactivée)"
            it = QListWidgetItem(("● " if propre else "   ") + nom + etat)
            it.setData(ROLE, ("defaut", k))
            if propre:
                it.setToolTip("Réglages propres à cette caméra")
            self.liste.addItem(it)
        entete("Alertes personnalisées" + (" de cette caméra" if self.url else " (toutes les caméras)"))
        regles = self._regles()
        for i, r in enumerate(regles):
            rr = AlertRule.from_dict(r)
            it = QListWidgetItem(f"   {rr.nom}" + ("" if rr.active else "  (désactivée)"))
            it.setData(ROLE, ("regle", i))
            it.setToolTip(rr.description())
            self.liste.addItem(it)
        if not regles:
            it = QListWidgetItem("   (aucune : « + Nouvelle alerte »)")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.liste.addItem(it)
        self._loading = False
        cible = select or self._sel
        for i in range(self.liste.count()):
            if self.liste.item(i).data(ROLE) == cible:
                self.liste.setCurrentRow(i)
                return
        self._sel = None
        self.pages.setCurrentIndex(0)
        self._buttons()

    def _buttons(self) -> None:
        regle = bool(self._sel and self._sel[0] == "regle")
        self.b_dup.setEnabled(regle)
        self.b_del.setEnabled(regle)

    # ================================================================== sélection
    def _on_select(self, cur, _prev=None) -> None:
        if self._loading:
            return
        self._sel = cur.data(ROLE) if cur is not None else None
        self._buttons()
        if not self._sel:
            self.pages.setCurrentIndex(0)
        elif self._sel[0] == "defaut":
            self._load_defaut(self._sel[1])
            self.pages.setCurrentIndex(1)
        else:
            self._load_regle(self._sel[1])
            self.pages.setCurrentIndex(2)

    def _defaut_effectif(self, kind: str) -> dict:
        d = dict(self.data["general"]["defauts"].get(kind) or defaut_reglages(kind, self.core.settings))
        if self.url:
            d.update((self._cam() or {}).get("defauts", {}).get(kind, {}))
        return d

    def _load_defaut(self, kind: str) -> None:
        self._loading = True
        nom, desc, unite, _champ, base = DEFAUTS[kind]
        self.d_titre.setText(f"<b>{nom}</b>")
        self.d_desc.setText(desc + f" Gravité automatique : {GRAVITES_NOMS[base]}.")
        propre = bool(self.url and (self._cam() or {}).get("defauts", {}).get(kind))
        self.d_herite.setVisible(bool(self.url))
        self.d_herite.setChecked(not propre)
        d = self._defaut_effectif(kind)
        self.d_active.setChecked(bool(d.get("active", True)))
        self.d_popup.setChecked(bool(d.get("popup", True)))
        self.d_son.setChecked(bool(d.get("son", True)))
        self.d_grav.setCurrentIndex(max(0, self.d_grav.findData(int(d.get("gravite", 0) or 0))))
        self.d_seuil_lab.setVisible(unite is not None)
        self.d_seuil.setVisible(unite is not None)
        if unite is not None:
            self.d_seuil.setSuffix(f" {unite}")
            self.d_seuil.setValue(float(d.get("seuil", 1) or 1))
        self._enable_defaut()
        self._loading = False

    def _enable_defaut(self) -> None:
        on = not (self.url and self.d_herite.isChecked())
        for w in (self.d_active, self.d_popup, self.d_son, self.d_grav, self.d_seuil):
            w.setEnabled(on)

    def _defaut_changed(self, *_a) -> None:
        if self._loading or not self._sel or self._sel[0] != "defaut":
            return
        kind = self._sel[1]
        vals = {"active": self.d_active.isChecked(), "popup": self.d_popup.isChecked(), "son": self.d_son.isChecked(),
                "gravite": int(self.d_grav.currentData() or 0)}
        if DEFAUTS[kind][2] is not None:
            vals["seuil"] = float(self.d_seuil.value())
        if not self.url:
            self.data["general"]["defauts"].setdefault(kind, {}).update(vals)
        else:
            cam = self._cam(create=True)
            if self.d_herite.isChecked():
                cam["defauts"].pop(kind, None)
                self._loading = True
                self._load_defaut(kind)                    # affiche les valeurs générales
            else:
                cam["defauts"][kind] = vals
        self._enable_defaut()
        self._mark()
        self._refresh_item_text()

    # ------------------------------------------------------------------ règles
    def _load_regle(self, i: int) -> None:
        regles = self._regles()
        if not 0 <= i < len(regles):
            return
        r = AlertRule.from_dict(regles[i])
        self._loading = True
        self.r_nom.setText(r.nom)
        self.r_active.setChecked(r.active)
        self.r_decl.setCurrentIndex(max(0, self.r_decl.findData(r.declencheur)))
        self.r_pers.setChecked(0 in r.classes)
        self.r_veh.setChecked(1 in r.classes)
        self.r_zone.clear()
        self.r_zone.addItem("Toute l'image", "")
        for z in self._zones:
            self.r_zone.addItem(z, z)
        if r.zone and self.r_zone.findData(r.zone) < 0:
            self.r_zone.addItem(r.zone, r.zone)
        self.r_zone.setCurrentIndex(max(0, self.r_zone.findData(r.zone)))
        self.r_ligne.clear()
        for l in self._lignes:
            self.r_ligne.addItem(l, l)
        if r.ligne and self.r_ligne.findData(r.ligne) < 0:
            self.r_ligne.addItem(r.ligne, r.ligne)
        self.r_ligne.setCurrentIndex(max(0, self.r_ligne.findData(r.ligne)))
        self.r_sens.setCurrentIndex(max(0, self.r_sens.findData(r.sens)))
        self.r_seuil.setValue(float(r.seuil))
        self.r_delai.setValue(float(r.delai_s))
        self.r_h1.setTime(QTime.fromString(r.heure_debut, "HH:mm"))
        self.r_h2.setTime(QTime.fromString(r.heure_fin, "HH:mm"))
        for j, c in enumerate(self.r_jours):
            c.setChecked(j in r.jours)
        self.r_grav.setCurrentIndex(max(0, self.r_grav.findData(r.gravite)))
        self.r_popup.setChecked(r.popup)
        self.r_son.setChecked(r.son)
        self._loading = False
        self._regle_visibility(r)

    def _regle_visibility(self, r: AlertRule) -> None:
        nom, desc, unite = DECLENCHEURS[r.declencheur]
        self.r_decl_desc.setText(desc)
        ligne = r.declencheur == "ligne"
        for w in (self.r_ligne, self.r_ligne_lab, self.r_sens, self.r_sens_lab):
            w.setVisible(ligne)
        self.r_zone.setEnabled(not ligne)
        for w in (self.r_seuil, self.r_seuil_lab):
            w.setVisible(unite is not None)
        if unite is not None:
            self.r_seuil.setSuffix(f" {unite}")
        for w in (self.r_delai, self.r_delai_lab):
            w.setVisible(r.declencheur in ("nombre", "bouchon"))
        self.r_resume.setText(r.description())

    def _regle_changed(self, *_a) -> None:
        if self._loading or not self._sel or self._sel[0] != "regle":
            return
        regles = self._regles()
        i = self._sel[1]
        if not 0 <= i < len(regles):
            return
        txt = self.r_zone.currentText().strip()
        zone = "" if txt in ("", "Toute l'image") else txt
        r = AlertRule.from_dict({
            **regles[i],
            "nom": self.r_nom.text().strip() or "Alerte sans nom",
            "active": self.r_active.isChecked(),
            "declencheur": self.r_decl.currentData(),
            "classes": [c for c, w in ((0, self.r_pers), (1, self.r_veh)) if w.isChecked()] or [0, 1],
            "zone": zone or "",
            "ligne": self.r_ligne.currentText().strip(),
            "sens": self.r_sens.currentData(),
            "seuil": float(self.r_seuil.value()),
            "delai_s": float(self.r_delai.value()),
            "heure_debut": self.r_h1.time().toString("HH:mm"),
            "heure_fin": self.r_h2.time().toString("HH:mm"),
            "jours": [j for j, c in enumerate(self.r_jours) if c.isChecked()],
            "gravite": int(self.r_grav.currentData() or 2),
            "popup": self.r_popup.isChecked(),
            "son": self.r_son.isChecked(),
        })
        regles[i] = r.to_dict()
        self._regle_visibility(r)
        self._mark()
        self._refresh_item_text()

    def _refresh_item_text(self) -> None:
        it = self.liste.currentItem()
        if it is None or not self._sel:
            return
        if self._sel[0] == "regle":
            r = AlertRule.from_dict(self._regles()[self._sel[1]])
            it.setText(f"   {r.nom}" + ("" if r.active else "  (désactivée)"))
            it.setToolTip(r.description())
        else:
            k = self._sel[1]
            propre = bool(self.url and (self._cam() or {}).get("defauts", {}).get(k))
            etat = "" if self._defaut_effectif(k).get("active", True) else "  (désactivée)"
            it.setText(("● " if propre else "   ") + DEFAUTS[k][0] + etat)

    def _new_rule(self) -> None:
        regles = self._regles(create=True)
        pris = {r.get("nom") for r in regles}
        nom, k = "Nouvelle alerte", 2
        while nom in pris:
            nom, k = f"Nouvelle alerte {k}", k + 1
        # créée désactivée : réglée par défaut sur « apparition, toute l'image », elle se déclencherait à chaque objet
        regles.append(AlertRule(nom=nom, active=False).to_dict())
        self._mark()
        self.note.setText("Nouvelle alerte créée désactivée : réglez-la, puis cochez « Alerte active ».")
        self._fill_list(("regle", len(regles) - 1))
        self.r_nom.setFocus()
        self.r_nom.selectAll()

    def _dup_rule(self) -> None:
        if not self._sel or self._sel[0] != "regle":
            return
        regles = self._regles()
        r = deepcopy(regles[self._sel[1]])
        r.pop("id", None)
        r["active"] = False                            # copie désactivée, le temps de la modifier
        r["nom"] = f"{r.get('nom', 'Alerte')} (copie)"
        regles.append(AlertRule.from_dict(r).to_dict())
        self._mark()
        self._fill_list(("regle", len(regles) - 1))

    def _del_rule(self) -> None:
        if not self._sel or self._sel[0] != "regle":
            return
        regles = self._regles()
        i = self._sel[1]
        if QMessageBox.question(self, "Alertes", f"Supprimer l'alerte « {regles[i].get('nom')} » ?") \
                != QMessageBox.StandardButton.Yes:
            return
        del regles[i]
        self._sel = None
        self._mark()
        self._fill_list()

    # ================================================================== enregistrement
    def _mark(self) -> None:
        self.dirty = True
        self.note.setText("Modifications non appliquées")

    def apply(self) -> None:
        try:
            self.core.alert_store.save(self.data)
            self.core.reload_alerts()
        except Exception as e:                         # noqa: BLE001
            QMessageBox.critical(self, "Alertes", f"Impossible d'enregistrer les alertes :\n{e}")
            return
        url, sel = self.url, self._sel
        self.data = self.core.alert_store.data()
        self.dirty = False
        self.note.setText("Alertes enregistrées et appliquées.")
        if url and url not in self.data.get("cameras", {}) and sel and sel[0] == "regle":
            sel = None
        self._sel = sel
        self._fill_list(sel)

    def _peut_fermer(self) -> bool:
        """Modifications non appliquées : propose de les appliquer. False si l'utilisateur annule."""
        if not self.dirty:
            return True
        r = QMessageBox.question(self, "Alertes", "Appliquer les modifications avant de fermer ?",
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                 | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Cancel:
            return False
        if r == QMessageBox.StandardButton.Yes:
            self.apply()
        self.dirty = False                             # « Non » : modifications abandonnées
        return True

    def reject(self) -> None:                          # touche Échap (et croix, via QDialog.closeEvent)
        if self._peut_fermer():
            super().reject()

    def closeEvent(self, e) -> None:
        if not self._peut_fermer():
            e.ignore()
            return
        super().closeEvent(e)
