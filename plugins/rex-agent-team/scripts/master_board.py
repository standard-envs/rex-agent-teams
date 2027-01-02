"""master_board: every lane's work on one page, for the person: how the models compare by type of work, and each piece
of work with the orchestrator's grade, the person's own and the two together. board_server serves it at /master.

The grades are the ones `board models` and `board work` read (master_grades, as the Mac last sent them). The person's own
grade is a note in the record of the lane whose board they were on; update_master in sync/setup.sql makes it half of the
piece's grade. Until the Mac has copied it and sent the grades back, the page shows it as not counted yet."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import board
import human
from board import esc

CSS = """
.wrap>*,section{min-width:0}
.back{font:12px var(--mono);color:var(--fg2)}
.best{font-weight:600;color:var(--ready)}
.cmp td:first-child{min-width:12em;max-width:26em;overflow-wrap:anywhere}
.cmp td.n{white-space:nowrap}
.words{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12.5px;color:var(--fg2)}
.run{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 12px;margin-bottom:10px;min-width:0}
.run>summary{cursor:pointer;font-weight:600}.run>summary .mono{font-weight:400}
.piece{border-top:1px solid var(--line);padding:6px 0;min-width:0}
.piece>summary{cursor:pointer;display:grid;gap:2px 10px;grid-template-columns:minmax(8rem,1.3fr) minmax(7rem,1.2fr) minmax(7rem,1fr) 4.5rem 4.5rem 4.5rem;list-style:none}
.piece>summary::-webkit-details-marker{display:none}
.piece>summary>*{min-width:0;overflow-wrap:anywhere}
.piece dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:3px 12px;margin:8px 0;font-size:12.5px}
.piece dt{color:var(--fg2)}.piece dd{margin:0;overflow-wrap:anywhere}
.heads{display:grid;gap:2px 10px;grid-template-columns:minmax(8rem,1.3fr) minmax(7rem,1.2fr) minmax(7rem,1fr) 4.5rem 4.5rem 4.5rem;margin-top:8px;color:var(--fg2);font-size:11px;text-transform:uppercase;letter-spacing:.04em}
.rate{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0}
.rate select,.rate input[type=text],.rate button{font:13px var(--sans);color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:4px 8px}
.rate input[type=text]{flex:1 1 16em;min-width:0}.rate button{cursor:pointer}
@media (max-width:640px){.heads{display:none}.piece>summary{grid-template-columns:1fr 1fr 1fr}.piece>summary>*:nth-child(-n+3){grid-column:1/-1}
.piece>summary>*[data-h]::before{content:attr(data-h) " ";color:var(--fg2);font-size:11px}}
"""
# a saved grade lands on its piece: open what it is folded in
JS = """
if(location.search)history.replaceState(null,'','/master'+location.hash);
const at=location.hash&&document.getElementById(decodeURIComponent(location.hash.slice(1)));
if(at){for(let e=at;e;e=e.parentElement)if(e.tagName==='DETAILS')e.open=true;at.scrollIntoView({block:'center'})}
"""
FIELDS = ("lane", "run", "ticket", "attempt", "grade", "why")  # what a form on the page sends


def rate(run: Path, by: str, given: dict[str, str]) -> str:
    """Save the person's own grade of one piece of work, or with no ticket of a whole run; no letter takes back the
    one they gave it before. `given` has FIELDS, as the page's form sends them. Returns what was saved."""
    grade, why = given["grade"], given["why"].strip()
    if not given["lane"] or not given["run"] or not given["attempt"].isdecimal():
        raise board.BoardError("a grade names a lane, its run, and a piece of work by ticket and attempt")
    if grade and grade not in board.GRADES:
        raise board.BoardError(f"a grade is one of {', '.join(board.GRADES)}, not {grade!r}")
    why = why and board.one_line(why, "the reason", board.COMMENT_MAX)
    of = {k: given[k] for k in ("lane", "run", "ticket")} | {"attempt": int(given["attempt"])}
    board.pg_store(run).rate(of | {"points": board.GRADES.get(grade), "why": why}, by)
    return f"{grade or 'no grade'} for {given['ticket'] or 'the whole run'} in {given['lane']}"


def pieces(run: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every model's row, the best first, and every piece of work, the newest first. A grade the person gave or took back
    on this board stands on its piece as `waits` until the Mac has counted that."""
    st = board.pg_store(run)
    every = st.master()
    said = [r["value"] | {"said_at": r["ts"]} for r in st.ratings()]

    def at(r: dict[str, Any]) -> Any:
        return board.parse_ts(r["said_at"])

    out = []
    for m in every:
        for g in m["results"]:
            g = {"run": "", "total": g["points"], "person": None, **g, "model": m["model"]}  # a Mac from before these sends none
            mine = [r for r in said if (r["lane"], r["run"]) == (g["lane"], g["run"])
                    and (r["ticket"], r["attempt"]) in (("", 0), (g["ticket"], g["attempt"]))]  # fmt: skip
            counted, back = g["person"], None
            if counted:
                back = next((r for r in mine if r["points"] is None and r["ticket"] == counted["ticket"] and at(r) > at(counted)), None)
                g["person"] = None if back else counted
            # first the one that counts already: it is the same one when they are as old
            newest = max((r for r in (g["person"], *mine) if r and r["points"] is not None), key=at, default=back)
            g["waits"] = None if newest is g["person"] else newest
            out.append(g)
    return every, sorted(out, key=lambda g: g.get("graded_at") or "", reverse=True)


def worth(points: float | None) -> str:
    return "-" if points is None else f"<b>{board.letter(points)}</b> {points:g}"


def compare(every: list[dict[str, Any]]) -> str:
    """The models side by side: overall, then for each type of work, the most graded first."""
    head = "".join(f'<th class="mono">{esc(m["model"])}</th>' for m in every)
    rows = [("everything", "", {m["model"]: (m["average"], m["tickets"]) for m in every})]
    rows += [(t["work"], t["means"] or "", {m: (a, n) for m, a, n in t["models"]}) for t in board.types_of(every)]
    out = []
    for name, means, by in rows:
        best = max(a for a, _ in by.values()) if len(by) > 1 else None  # one model alone is no comparison
        cells = "".join(
            f'<td class="n{" best" if by[m["model"]][0] == best else ""}">{board.letter(by[m["model"]][0])} {by[m["model"]][0]:.1f}'
            f' <span class="mono">({by[m["model"]][1]})</span></td>' if m["model"] in by else '<td class="n empty">-</td>'
            for m in every
        )
        out.append(f'<tr><td><b>{esc(name)}</b><div class="mono">{esc(means)}</div></td>{cells}</tr>')
    return f'<div class="box"><table class="cmp"><tr><th>Type of work</th>{head}</tr>{"".join(out)}</table></div>'


def good_and_bad(every: list[dict[str, Any]]) -> str:
    rows = "".join(
        f'<tr><td class="mono">{esc(m["model"])}</td><td class="words">{esc(m["good_at"] or "-")}</td>'
        f'<td class="words">{esc(m["bad_at"] or "-")}</td></tr>'
        for m in every if m["good_at"] or m["bad_at"]
    )
    table = f'<div class="box"><table><tr><th>Model</th><th>Good at</th><th>Bad at</th></tr>{rows}</table></div>'
    return f'<details class="more"><summary>what each run said the models are good and bad at</summary>{table}</details>' if rows else ""


def form(its: list[dict[str, Any]], ticket: str, label: str) -> str:
    """The person's box for one piece of work, or for the whole run `its` is: a letter and why. It starts on the grade
    they gave to just this before."""
    g = its[0]
    now = next((r for g in its for r in (g["waits"], g["person"]) if r and r["ticket"] == ticket), {})
    letter = board.letter(now.get("points"))
    options = "".join(f'<option{" selected" if x == letter else ""}>{x}</option>' for x in board.GRADES)
    fields = {"lane": g["lane"], "run": g["run"], "ticket": ticket, "attempt": str(g["attempt"] if ticket else 0)}
    hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v)}">' for k, v in fields.items())
    return (
        f'<form class="rate" method="post" action="/rate">{hidden}<label>{esc(label)} '
        f'<select name="grade"><option value="">no grade</option>{options}</select></label>'
        f'<input type="text" name="why" maxlength="{board.COMMENT_MAX}" placeholder="why, in your words" aria-label="why" value="{esc(now.get("why"))}">'
        "<button>Save</button></form>"
    )


def anchor(lane: str, of_run: str, ticket: str, attempt: Any) -> str:
    return "-".join(("g", lane, of_run, ticket, str(attempt))) if ticket else f"g-{lane}-{of_run}"


def piece(g: dict[str, Any]) -> str:
    lead = None if g.get("counted") is False else g["points"]
    mine = g["waits"] or g["person"] or {}
    yours = worth(mine.get("points")) + (' <span class="mono">not counted yet</span>' if g["waits"] else "")
    by = f'{g["model"]}{" " + g["effort"] if g["effort"] else ""}'
    told = [(p["part"], f"{p['grade']}, {p['why']}") for p in g.get("parts") or []]
    told += [("its plan", f"{g['plan']['grade']}, {g['plan']['why']}")] if g.get("plan") else []
    told += [(k.replace("_", " "), g[k]) for k in ("what_happened", "difficulty", "strengths", "weaknesses") if g[k]]
    told += [(f"{d['points']:+g}", d["why"]) for d in (*g["deductions"], *g["given_back"])]
    told += [(human.name(), f"{board.letter(mine['points'])}{', ' + mine['why'] if mine['why'] else ''}")] if mine.get("points") is not None else []
    words = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in told)
    return (
        f'<details class="piece" id="{esc(anchor(g["lane"], g["run"], g["ticket"], g["attempt"]))}"><summary>'
        f'<span><b>{esc(g["ticket"])}</b>{f" <span class=mono>PR {esc(g["pr"])}</span>" if g["pr"] else ""}</span>'
        f'<span>{esc(g["work"] or "no type given")}</span><span class="mono">{esc(by)}</span>'
        f'<span data-h="lead">{worth(lead)}</span><span data-h="yours">{yours}</span><span data-h="total">{worth(g["total"])}</span></summary>'
        f'<dl>{words}</dl>{form([g], g["ticket"], "Your grade")}</details>'
    )


def page(run: Path, notice: str = "") -> str:
    every, work = pieces(run)
    runs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for g in work:
        runs.setdefault((g["lane"], g["run"]), []).append(g)
    sections = []
    for (lane, of_run), its in runs.items():
        counted = [g["total"] for g in its if g["total"] is not None]
        average = worth(round(sum(counted) / len(counted), 2)) if counted else "not graded"
        sections.append(
            f'<details class="run" id="{esc(anchor(lane, of_run, "", 0))}"><summary>{esc(lane)} <span class="mono">{esc(of_run)} · '
            f'{board.plural(len(its), "piece")} · {average}</span></summary>'
            + (form(its, "", "Grade the whole run") if of_run else "")
            + '<div class="heads"><span>Ticket</span><span>Type of work</span><span>Model</span><span>Lead</span><span>Yours</span><span>Total</span></div>'
            + "".join(piece(g) for g in its) + "</details>"
        )
    told = f'<p class="notice" role="status">{esc(notice)}</p>' if notice else ""
    if every:
        body = (
            f"<section><h2>Models by type of work</h2>{compare(every)}{good_and_bad(every)}</section>"
            f'<section><h2>Work, by lane and run</h2>{"".join(sections)}</section>'
        )
    else:
        body = '<p class="empty">No grades from other lanes yet: the Mac sends them while it follows a lane.</p>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Master board</title>
<link rel="stylesheet" referrerpolicy="no-referrer" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600&display=swap">
<style>{board.CSS}{CSS}</style></head><body><div class="wrap">
<header><h1>Master board</h1>
<p class="sub">every lane's graded work · a grade of yours is half of the total, the lead's the other half</p>
<p><a class="back" href="/">Back to this lane's board</a></p>{told}</header>
{body}
</div><script>{JS}</script></body></html>
"""


def landing(given: dict[str, str]) -> str:
    """Where on the page a saved grade shows."""
    return anchor(*(given[k] for k in ("lane", "run", "ticket", "attempt")))
