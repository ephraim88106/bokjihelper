#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coupang_cards.py — 쿠팡 파트너스 상품 카드 자동 삽입 (재실행 안전 · 멱등)

    python3 coupang_cards.py              # 대상 글·허브에 카드 삽입/갱신
    python3 coupang_cards.py --check      # 파일은 건드리지 않고 현황만 (미적용 있으면 종료코드 1)
    python3 coupang_cards.py --dry-run    # 무엇이 바뀔지 미리보기 (파일 안 씀)
    python3 coupang_cards.py --list       # 글 → 카드 배정표만 출력
    python3 coupang_cards.py --file archive/2026-11-30-1-복지뉴스.html   # 한 파일만
    python3 coupang_cards.py --verbose    # 파일별 처리 내역 전부 출력

무엇을 하나
-----------
1) `archive/*.html` 중 **색인되는 글**(.noindex 목록에 없는 글)만 대상으로 삼는다.
   미색인 257편·정적 페이지·claude/ 미발행 초안은 건드리지 않는다.
2) 카드 배정
   · 2026-11-30 까지 발행된 글 = 승인된 배정표(FILE_CARDS, 36편) 그대로. 표에 없으면 카드 없음.
   · 2026-12-01 이후 새 글 = 제목 키워드 규칙(RULES)으로 자동 판정. 민감 주제(BLOCK)는 제외.
3) 삽입 위치
   · 글   — `<div class="disclaimer">…</div>` 다음, `<div class="written">` 바로 앞에 1개
   · 허브 — `<div class="hub-other">` 앞에 대표 카드 1개 (jobs 는 상품이 없어 의도적 비움)
   이미 마커가 있으면 마커 사이만 교체한다 → 몇 번을 돌려도 결과가 같다.
4) `article.html` 의 하단 공통 CTA(link.coupang.com/a/eiMhxP)는 카드가 들어간 글에서 숨긴다.
   (그 글이 iframe 으로 article.html?id= 안에 뜨면 쿠팡 블록이 두 개 겹치기 때문)
   대상 글 번호 목록은 COUPANG:CTA-HIDE 마커 사이에 자동 생성된다 — 직접 고치지 않는다.

마커
----
    <!-- COUPANG-CARD:BEGIN key=<상품키> -->          (글)
    <!-- COUPANG-CARD:BEGIN key=<상품키> scope=hub --> (허브)
    ...카드 HTML...
    <!-- COUPANG-CARD:END -->

주의
----
- 카드에는 **가격을 쓰지 않는다**(표시광고법 리스크). "가격·재고는 쿠팡에서 확인하세요"만 적는다.
- 쿠팡 파트너스 대가성 고지 문구는 카드마다 1줄 필수(DISCLOSURE).
- 상품 데이터는 coupang-products.json. 이 파일에도 이 스크립트에도 비밀키를 두지 않는다.
"""

import os, re, sys, json, html as htmlmod

ROOT = os.path.dirname(os.path.abspath(__file__))
PRODUCTS_FILE = os.path.join(ROOT, "coupang-products.json")
NOINDEX_FILE = os.path.join(ROOT, ".noindex")
ARTICLE_FILE = os.path.join(ROOT, "article.html")
POSTS_CONTENT_FILE = os.path.join(ROOT, "posts-content.js")

# ── 대상 범위 ────────────────────────────────────────────────────────────────
ARCHIVE_DIR = "archive"
ANCHOR_ARTICLE = '<div class="written">'
ANCHOR_HUB = '<div class="hub-other">'
BASE_INDENT = "  "

# 색인하지 않는 예외 파일 (bokjihelper-card-rules.json skip_names)
SKIP_NAMES = {
    "2026-04-05_posts_update.html", "2026-04-06-기초연금-인상.html",
    "2026_고유가_피해지원금.html", "2026_육아휴직_개편.html", "2026_청년월세지원.html",
    "welfare_oil_relief_2026.html", "welfare_youth_rent_2026.html",
    "아동수당_만13세까지_단계적_확대.html",
    "아이돌봄서비스_2026년_대폭_확대.html",
}

# 승인 배정표가 확정된 마지막 발행일 — 이 날짜까지의 글은 FILE_CARDS 표만 따른다.
FROZEN_UNTIL = "2026-11-30"

# ── 마커 ─────────────────────────────────────────────────────────────────────
BEGIN_FMT = "<!-- COUPANG-CARD:BEGIN key={key} -->"
BEGIN_FMT_HUB = "<!-- COUPANG-CARD:BEGIN key={key} scope=hub -->"
END_MARK = "<!-- COUPANG-CARD:END -->"
BEGIN_RE = re.compile(r"<!--\s*COUPANG-CARD:BEGIN\b[^>]*?-->")
SPAN_RE = re.compile(
    r"[ \t]*<!--\s*COUPANG-CARD:BEGIN\b[^>]*?-->.*?[ \t]*<!--\s*COUPANG-CARD:END\s*-->\n?",
    re.S)

CTA_BEGIN = "<!-- COUPANG:CTA-HIDE:BEGIN (coupang_cards.py 자동 생성 — 직접 수정 금지) -->"
CTA_END = "<!-- COUPANG:CTA-HIDE:END -->"
CTA_SPAN_RE = re.compile(
    r"[ \t]*" + re.escape(CTA_BEGIN) + r".*?" + re.escape(CTA_END) + r"\n?", re.S)

# ── 카드 배정: 승인표 (2026-12-01 승인 · scratch/bokji/mapping.json 36편) ─────
FILE_CARDS = {
    "2026-08-12-1-복지뉴스.html": "doc_tray",
    "2026-08-15-1-복지뉴스.html": "draft_tape",
    "2026-08-20-1-복지뉴스.html": "call_bell",
    "2026-08-23-1-복지뉴스.html": "doc_tray",
    "2026-08-25-1-복지뉴스.html": "timer",
    "2026-08-26-1-복지뉴스.html": "wipes",
    "2026-08-30-1-복지뉴스.html": "cushion",
    "2026-09-04-1-복지뉴스.html": "timer",
    "2026-09-06-1-복지뉴스.html": "cushion",
    "2026-09-22-1-복지뉴스.html": "bath_chair",
    "2026-09-23-1-복지뉴스.html": "timer",
    "2026-09-25-1-복지뉴스.html": "ledger",
    "2026-09-26-1-복지뉴스.html": "ledger",
    "2026-09-29-1-복지뉴스.html": "body_pillow",
    "2026-09-30-1-복지뉴스.html": "wipes",
    "2026-10-01-1-복지뉴스.html": "bath_chair",
    "2026-10-03-1-복지뉴스.html": "mouthwash",
    "2026-10-04-1-복지뉴스.html": "pill_box",
    "2026-10-05-1-복지뉴스.html": "draft_tape",
    "2026-10-06-1-복지뉴스.html": "cushion",
    "2026-10-10-1-복지뉴스.html": "body_pillow",
    "2026-10-12-1-복지뉴스.html": "draft_tape",
    "2026-10-18-1-복지뉴스.html": "wipes",
    "2026-10-20-1-복지뉴스.html": "wipes",
    "2026-10-22-1-복지뉴스.html": "magnifier",
    "2026-10-23-1-복지뉴스.html": "cushion",
    "2026-10-28-1-복지뉴스.html": "magnifier",
    "2026-11-12-1-복지뉴스.html": "diaper",
    "2026-11-15-1-복지뉴스.html": "draft_tape",
    "2026-11-19-1-복지뉴스.html": "draft_tape",
    "2026-11-21-1-복지뉴스.html": "call_bell",
    "2026-11-23-1-복지뉴스.html": "pill_box",
    "2026-11-24-1-복지뉴스.html": "draft_tape",
    "2026-11-26-1-복지뉴스.html": "nursing_pillow",
    "2026-11-29-1-복지뉴스.html": "cushion",
    "2026-11-30-1-복지뉴스.html": "diaper",
}

# ── 허브 대표 카드 (8곳 중 jobs 는 카드 없음) ────────────────────────────────
HUB_CARDS = {
    "health": "doc_tray",
    "jobs": None,          # 실업급여·장려금·자활근로는 절차 안내 — 의도적 비움
    "care": "cushion",
    "child": "wipes",
    "living": "draft_tape",
    "housing": "draft_tape",
    "disability": "bath_chair",
    "basics": "doc_tray",
}
HUB_DESC = {
    "health": "진료비 영수증·환급 신청 서류",
    "care": "재가 돌봄을 시작할 때",
    "child": "영유아 가구가 매달 다시 사는",
    "living": "전기·가스 요금을 줄이는",
    "housing": "임대주택·전세 살이 난방비를 줄이는",
    "disability": "활동지원 목욕 보조",
    "basics": "소득인정액·차상위 판정 증빙서류",
}

# ── 새 글 자동 판정 규칙 (승인표 이후 발행분) ────────────────────────────────
#  앞에서부터 먼저 맞는 것을 쓴다.
RULES = [
    (r"임플란트|틀니|치과", "mouthwash"),
    (r"배변|기저귀", "diaper"),
    (r"복지용구|욕창|와상|장기요양|재가급여|가사간병|가족요양|주야간보호|방문요양", "cushion"),
    (r"응급안전|독거노인|맞춤돌봄", "call_bell"),
    (r"치매", "pill_box"),
    (r"활동지원", "bath_chair"),
    (r"산후도우미|산모", "nursing_pillow"),
    (r"임신|임산부|출산진료비", "body_pillow"),
    (r"부모급여|첫만남|양육수당|보육료|아이돌봄|영아|영유아", "wipes"),
    (r"전기요금|도시가스|에너지바우처|연탄|난방", "draft_tape"),
    (r"주거급여|전세임대|영구임대", "draft_tape"),
    (r"소득인정액|차상위", "doc_tray"),
    (r"저축계좌|적금", "ledger"),
    (r"내일배움카드|평생교육|훈련비", "timer"),
    (r"교육활동지원비|교육급여", "timer"),
    (r"선정기준액|감액률", "magnifier"),
]
# 어떤 규칙에도 걸리지 않아도 이 주제면 카드를 넣지 않는다
BLOCK = re.compile(r"생계급여|수급자|교육급여만|장제|해산급여|유족연금|사망|분할연금|이혼|"
                   r"유산|사산|입양|학대|자살|고독사|긴급복지|재난적의료비")

# ── 카드 HTML ────────────────────────────────────────────────────────────────
CARD_CSS = """<style>
.cp-card{box-sizing:border-box;margin:26px 0 10px;padding:16px 18px;border:1px solid #ffcc80;border-radius:12px;background:#fffaf3;font-family:'Noto Sans KR',-apple-system,BlinkMacSystemFont,sans-serif;text-align:left}
.cp-card *{box-sizing:border-box}
.cp-card .cp-kicker{display:inline-block;margin:0 0 12px;padding:3px 10px;border-radius:999px;background:#fff3e0;color:#e65100;font-size:11.5px;font-weight:800;letter-spacing:.02em}
.cp-card .cp-row{display:flex;gap:14px;align-items:flex-start}
.cp-card .cp-thumb{width:88px;height:88px;object-fit:cover;border:1px solid #ffe0b2;border-radius:8px;background:#fff;flex:none}
.cp-card .cp-body{min-width:0}
.cp-card .cp-name{margin:0 0 6px;font-size:14.5px;font-weight:800;line-height:1.45;color:#1a1a1a;word-break:keep-all}
.cp-card .cp-why{margin:0 0 10px;font-size:13px;line-height:1.6;color:#5b6672;word-break:keep-all}
.cp-card .cp-link{margin:0;line-height:1.2}
.cp-card .cp-btn{display:inline-block;padding:8px 16px;border-radius:999px;background:#e65100;color:#fff;font-size:13px;font-weight:800;text-decoration:none}
.cp-card .cp-note{margin:12px 0 0;font-size:11.5px;color:#8a9099}
.cp-card .cp-disc{margin:4px 0 0;font-size:11.5px;line-height:1.6;color:#a0a6ad}
.cp-card.cp-hub{background:#fbfcfd;border-color:#e3e8ee}
.cp-card.cp-hub .cp-kicker{background:#eef3f8;color:#1a5f8a}
.cp-card.cp-hub .cp-thumb{border-color:#e8ecf1}
.cp-card.cp-hub .cp-btn{background:#1a5f8a}
@media(max-width:520px){.cp-card .cp-thumb{width:64px;height:64px}}
</style>"""


def esc(s):
    return htmlmod.escape(s, quote=True)


def card_html(key, prod, cfg, hub=False, ind=BASE_INDENT):
    """카드 블록 1개 — 마커 포함. 가격은 쓰지 않는다."""
    rocket = "로켓배송 · " if prod.get("rocket") else ""
    kicker = "🛒 이 분야 준비물" if hub else "🛒 이 글의 준비물"
    begin = (BEGIN_FMT_HUB if hub else BEGIN_FMT).format(key=key)
    lines = [
        begin,
        '<div class="cp-card%s" data-coupang-card="%s">' % (" cp-hub" if hub else "", esc(key)),
        CARD_CSS,
        '<p class="cp-kicker">%s</p>' % kicker,
        '<div class="cp-row">',
        '<img class="cp-thumb" src="%s" alt="%s" width="88" height="88" loading="lazy">'
        % (esc(prod["image"]), esc(prod["name"])),
        '<div class="cp-body">',
        '<p class="cp-name">%s</p>' % esc(prod["name"]),
        '<p class="cp-why">%s</p>' % esc(prod["why"]),
        '<p class="cp-link"><a class="cp-btn" href="%s" target="_blank" '
        'rel="nofollow sponsored noopener">쿠팡에서 보기 →</a></p>' % esc(prod["url"]),
        "</div>",
        "</div>",
        '<p class="cp-note">%s%s</p>' % (rocket, esc(cfg["price_note"])),
        '<p class="cp-disc">%s</p>' % esc(cfg["disclosure"]),
        "</div>",
        END_MARK,
    ]
    return "\n".join((ind + ln) if ln.strip() else "" for ln in "\n".join(lines).split("\n"))


# ── 파일 읽기/판정 ───────────────────────────────────────────────────────────
def _noindex_set():
    if not os.path.exists(NOINDEX_FILE):
        return set()
    out = set()
    for line in open(NOINDEX_FILE, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if line:
            out.add(line.lstrip("/"))
    return out


NOINDEX = _noindex_set()


def title_of(s):
    m = re.search(r"<title>(.*?)</title>", s, re.S)
    return htmlmod.unescape(m.group(1)).strip() if m else ""


def date_of(name):
    m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
    return m.group(1) if m else ""


def is_indexed_post(name):
    if name in SKIP_NAMES:
        return False
    if not re.match(r"\d{4}-\d{2}-\d{2}-.*\.html$", name):
        return False
    return (ARCHIVE_DIR + "/" + name) not in NOINDEX


def decide_archive(name, s):
    """(card_key or None, 이유)"""
    if name in FILE_CARDS:
        return FILE_CARDS[name], "승인 배정표"
    d = date_of(name)
    if not d or d <= FROZEN_UNTIL:
        return None, "승인표에 없는 기존 글 — 카드 없음"
    title = title_of(s)
    if BLOCK.search(title):
        return None, "민감 주제 — 카드 없음"
    for pat, key in RULES:
        if re.search(pat, title):
            return key, "규칙 매칭"
    return None, "규칙 매칭 없음"


def hub_of(rel):
    m = re.match(r"([a-z]+)/index\.html$", rel)
    return m.group(1) if m else None


def targets():
    out = []
    adir = os.path.join(ROOT, ARCHIVE_DIR)
    for f in sorted(os.listdir(adir)):
        if f.endswith(".html") and is_indexed_post(f):
            out.append(ARCHIVE_DIR + "/" + f)
    for h in HUB_CARDS:
        p = "%s/index.html" % h
        if os.path.exists(os.path.join(ROOT, p)):
            out.append(p)
    return out


# ── 삽입/교체 ────────────────────────────────────────────────────────────────
def anchor_indent(s, anchor):
    """앵커가 정확히 1회일 때 그 줄의 들여쓰기를 돌려준다. 아니면 None."""
    if s.count(anchor) != 1:
        return None
    i = s.index(anchor)
    line_start = s.rfind("\n", 0, i) + 1
    if s[line_start:i].strip():           # 앵커 앞에 다른 내용이 같은 줄에 있으면 포기
        return None
    return s[line_start:i]


def process(rel, s, cfg, write=True):
    """(상태, 새 HTML or None, 이유)"""
    hub = hub_of(rel)
    if hub:
        key, why = HUB_CARDS.get(hub), "허브 대표 카드"
        if key is None:
            why = "허브 카드 없음(의도적 비움)"
        anchor = ANCHOR_HUB
    else:
        key, why = decide_archive(os.path.basename(rel), s)
        anchor = ANCHOR_ARTICLE

    has = BEGIN_RE.search(s) is not None
    if key is None:
        if has:
            return ("removed" if write else "would-remove"), SPAN_RE.sub("", s, count=1), "카드 없음 — 기존 마커 삭제"
        return "unchanged", None, why
    if key not in cfg["products"]:
        return "skipped", None, "상품 데이터 없음: %s" % key

    prod = cfg["products"][key]
    if has:
        m = SPAN_RE.search(s)
        if not m:
            return "skipped", None, "마커 짝이 맞지 않음(수동 확인 필요)"
        old = m.group(0)
        indent = re.match(r"[ \t]*", old).group(0)      # 기존 블록의 들여쓰기를 그대로 살린다
        block = card_html(key, prod, cfg, hub=bool(hub), ind=indent)
        if old.rstrip("\n") == block.rstrip("\n"):
            return "unchanged", None, "%s 유지" % key
        return ("replaced" if write else "would-replace"), s[:m.start()] + block + "\n" + s[m.end():], "%s 교체" % key

    indent = anchor_indent(s, anchor)
    if indent is None:
        return "skipped", None, "삽입 지점 없음(%s 가 1회가 아님)" % anchor
    block = card_html(key, prod, cfg, hub=bool(hub), ind=indent)
    i = s.index(anchor)
    line_start = s.rfind("\n", 0, i) + 1
    new = s[:line_start] + block + "\n\n" + s[line_start:]
    return ("inserted" if write else "would-insert"), new, "%s 삽입" % key


# ── article.html 하단 공통 CTA 정리 ──────────────────────────────────────────
def carded_post_ids(cfg):
    """posts-content.js 의 iframe 글번호 → 카드가 들어가는 글번호 집합."""
    if not os.path.exists(POSTS_CONTENT_FILE):
        return []
    src = open(POSTS_CONTENT_FILE, encoding="utf-8").read()
    pairs = re.findall(r"(\d+):\s*\"<iframe src=\\\"archive/([^\\\"]+)\\\"", src)
    ids = []
    for pid, fname in pairs:
        path = os.path.join(ROOT, ARCHIVE_DIR, fname)
        if not os.path.exists(path):
            continue
        s = open(path, encoding="utf-8").read()
        key, _ = decide_archive(fname, s) if is_indexed_post(fname) else (None, "")
        if key:
            ids.append(int(pid))
    return sorted(set(ids))


def cta_block(ids):
    return "\n".join([
        CTA_BEGIN,
        "<script>",
        "(function(){",
        "  var carded = [%s];" % ", ".join(str(i) for i in ids),
        "  var id = parseInt(new URLSearchParams(location.search).get('id'), 10) || 0;",
        "  if (carded.indexOf(id) !== -1) {",
        "    var el = document.querySelector('.coupang-partners-cta');",
        "    if (el) el.style.display = 'none';",
        "  }",
        "})();",
        "</script>",
        CTA_END,
    ])


def ensure_cta_class(s):
    """공통 CTA div 에 coupang-partners-cta 클래스를 붙인다(1회성, 멱등)."""
    if "coupang-partners-cta" in s:
        return s, False
    i = s.find("link.coupang.com/a/eiMhxP")
    if i == -1:
        return s, False
    j = s.rfind("<div ", 0, i)
    if j == -1:
        return s, False
    end = s.find(">", j)
    tag = s[j:end + 1]
    if "class=" in tag:
        return s, False
    new_tag = tag[:4] + ' class="coupang-partners-cta"' + tag[4:]
    return s[:j] + new_tag + s[end + 1:], True


def process_article(cfg, write=True):
    """(상태, 이유) — article.html 의 CTA 숨김 블록을 갱신한다."""
    if not os.path.exists(ARTICLE_FILE):
        return "skipped", "article.html 없음"
    s = open(ARTICLE_FILE, encoding="utf-8").read()
    orig = s
    s, class_added = ensure_cta_class(s)
    block = cta_block(carded_post_ids(cfg))
    m = CTA_SPAN_RE.search(s)
    if m:
        if m.group(0).strip() == block.strip():
            if class_added and write:
                open(ARTICLE_FILE, "w", encoding="utf-8").write(s)
                return "replaced", "CTA 클래스 추가"
            return "unchanged", "CTA 숨김 목록 최신"
        new = s[:m.start()] + block + "\n" + s[m.end():]
        state = "replaced" if write else "would-replace"
        why = "CTA 숨김 목록 갱신"
    else:
        i = s.rfind("</body>")
        if i == -1:
            return "skipped", "</body> 없음"
        new = s[:i] + block + "\n" + s[i:]
        state = "inserted" if write else "would-insert"
        why = "CTA 숨김 블록 삽입"
    if write and new != orig:
        open(ARTICLE_FILE, "w", encoding="utf-8").write(new)
    return state, why


# ── main ─────────────────────────────────────────────────────────────────────
def main(argv):
    check = "--check" in argv
    dry = "--dry-run" in argv
    show_list = "--list" in argv
    verbose = "--verbose" in argv or "-v" in argv
    only = argv[argv.index("--file") + 1] if "--file" in argv else None

    cfg = json.load(open(PRODUCTS_FILE, encoding="utf-8"))
    rels = [only] if only else targets()

    stats, changes, skipped = {}, [], []
    for rel in rels:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            print("  ⚠️ 없음: %s" % rel)
            continue
        s = open(path, encoding="utf-8").read()
        if show_list:
            if hub_of(rel):
                changes.append((rel, HUB_CARDS.get(hub_of(rel)), "허브"))
            else:
                k, w = decide_archive(os.path.basename(rel), s)
                changes.append((rel, k, w))
            continue
        state, new, why = process(rel, s, cfg, write=not (check or dry))
        stats[state] = stats.get(state, 0) + 1
        if state in ("inserted", "replaced", "removed",
                     "would-insert", "would-replace", "would-remove"):
            changes.append((rel, state, why))
        if state == "skipped":
            skipped.append((rel, why))
        if new is not None and not check and not dry:
            open(path, "w", encoding="utf-8").write(new)
        if verbose and state in ("inserted", "replaced", "removed"):
            print("  · %s — %s" % (rel, why))

    if show_list:
        cnt = {}
        for rel, key, why in changes:
            cnt[key] = cnt.get(key, 0) + 1
        print("대상 페이지 %d곳 (글 %d편 + 허브 %d곳)" % (
            len(changes),
            sum(1 for r, k, w in changes if not hub_of(r)),
            sum(1 for r, k, w in changes if hub_of(r))))
        for k in sorted(cnt, key=lambda x: (x is None, x or "")):
            print("  %-12s %2d" % (k or "카드 없음", cnt[k]))
        return 0

    if not only:
        astate, awhy = process_article(cfg, write=not (check or dry))
        stats["article-" + astate] = stats.get("article-" + astate, 0) + 1
        if astate in ("inserted", "replaced", "would-insert", "would-replace"):
            changes.append(("article.html", astate, "공통 CTA 숨김 — " + awhy))
        if verbose:
            print("  · article.html — %s (%s)" % (astate, awhy))

    print("[쿠팡 카드] " + ("점검" if check else ("미리보기" if dry else "적용")))
    for label, key in (("삽입", "inserted"), ("교체", "replaced"), ("삭제", "removed"),
                       ("(미리보기) 삽입", "would-insert"), ("(미리보기) 교체", "would-replace"),
                       ("(미리보기) 삭제", "would-remove"), ("변동 없음", "unchanged"),
                       ("건너뜀", "skipped")):
        if stats.get(key):
            print("  %-14s %d" % (label, stats[key]))
    pending = (stats.get("would-insert", 0) + stats.get("would-replace", 0)
               + stats.get("would-remove", 0))

    if check:
        if pending:
            print("  → 미적용/불일치 %d곳. `python3 coupang_cards.py` 로 적용하면 된다." % pending)
            return 1
        print("  ✅ 모든 대상 페이지가 규칙과 일치한다.")
        return 0
    if dry:
        for rel, state, why in changes[:60]:
            print("  · %s — %s (%s)" % (rel, state, why))
        return 0
    for rel, state, why in changes[:12]:
        print("  · %s — %s (%s)" % (rel, why, state))
    if len(changes) > 12:
        print("  · …외 %d곳" % (len(changes) - 12))
    for rel, why in skipped[:10]:
        print("  ⚠️ 건너뜀: %s — %s" % (rel, why))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
