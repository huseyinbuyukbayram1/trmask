"""A small list of common Turkish given names, used by the NAME detector.

Why a list at all? Recognising a person's name by *shape* alone ("two capitalised words")
matches half of every English or Turkish sentence. A given name that is almost never anything
else ("Mehmet", "Ayşe") is the cheapest signal that a capitalised pair is really a person.

Rules for what is in here (so the list stays honest):
* Common given names only; these are public vocabulary, not personal data about anyone.
* Names that are ALSO everyday words or brands ("Deniz" = sea, "Umut" = hope, "Can" = soul,
  "Barış" = peace, "Gül" = rose, "Yıldız" = star, "Pınar" = spring, "Nur" = light) are left
  out on purpose: they would flag "Deniz Bank" or "Can Holding". Those names are still caught
  when a cue word such as "Müşteri:" or "Ad Soyad:" is next to them.
* Stored in ASCII-folded, lower-case form: the detector folds the candidate the same way
  (ç->c, ğ->g, ı->i, ö->o, ş->s, ü->u), so "ŞÜKRÜ", "Şükrü" and "Sukru" all compare equal.

The list is deliberately short and incomplete. It is a precision-first heuristic, not a census.
"""

from __future__ import annotations

_MALE = """
abdullah abdurrahman adem ahmet ali alper arda ayhan batuhan bekir berkay bilal bulent burak
cengiz cetin cihan davut doruk efe emre enes ercan erdem erkan erol ersin ferhat fatih fikret
furkan gokhan halil hamza harun hasan hakan himmet huseyin ibrahim ilhan ilker ismail kaan
kadir kemal kenan kerem koray levent mahmut mehmet mert metin muhammed muhammet mucahit murat
mustafa necati nihat nuri oguz okan oktay omer onur orhan osman ramazan recep salih samet
selcuk selim serkan sercan sinan suleyman taner tarik taylan tayfun tolga tuncay turgut
umit vedat volkan yasin yavuz yunus yusuf zeki
"""

_FEMALE = """
aylin aysel aysun ayse beyza berna burcu buse busra canan cansu ceyda ceylan dilek duygu eda
ebru elif emel emine esma esra fadime fatma fidan gamze gizem gonca gulay gulsen gulsum hacer
handan hanife hatice havva hilal hulya ilknur irem kubra leyla melek melike meltem merve
meryem nazli neslihan nermin nesrin nilufer nurcan nursel nuray ozlem pelin rabia rukiye
rumeysa seda selin selma sema sena seher serap sevda sevil sevim sibel simge sinem songul
sumeyye tuba tugba ulku yasemin yeliz zehra zeliha zeynep zubeyde
"""

FIRST_NAMES: frozenset[str] = frozenset((_MALE + _FEMALE).split())
