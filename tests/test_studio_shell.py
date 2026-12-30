"""The studio's shell and design: where you are, what each screen says, and the shared parts.

The page is plain modules, so these run the files that ship under Node, with no browser."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STUDIO = REPO / "viewer" / "studio"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is required to execute browser ES modules")

BARREL = {"id": "aaaaaaaaaaaa", "name": "barrel <1>", "kind": "prop", "stage": "finished", "picture": "p/barrel.png",
          "model": "m/barrel.glb", "finished": "f/barrel.glb", "rigged": None, "clips": [], "props": [], "version": 2}
KNIGHT = {"id": "bbbbbbbbbbbb", "name": "knight", "kind": "character", "stage": "animated", "picture": "p/knight.png",
          "model": "m/knight.glb", "finished": "f/knight.glb", "rigged": "r/knight.glb",
          "clips": [{"name": "walk", "file": "a/walk.glb"}], "props": [], "version": 1, "main": True}
SHEET = {"id": "cccccccccccc", "name": "tools", "kind": "prop set", "stage": "finished", "picture": "p/tools.png",
         "model": "m/tools.glb", "finished": None, "rigged": None, "clips": [],
         "props": [{"name": "big_axe", "file": "s/axe.glb"}, {"name": "saw", "file": "s/saw.glb"}], "version": 1}
RUN = {"title": "a barrel", "plan": {"steps": ["picture", "model", "finished"]}, "done": ["picture"], "current": "model",
       "seconds": {"picture": 65}, "stepStarted": 1000, "made": {"picture": "p/new.png"}}


def _run(module: str, body: str):
    program = f"import * as m from {json.dumps((STUDIO / module).as_uri())};\n{body}"
    result = subprocess.run([NODE, "--input-type=module", "--eval", program],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def _log(expression: str) -> str:
    return f"console.log(JSON.stringify({expression}));"


# ------------------------------------------------------------------ where you are

@needs_node
def test_every_place_has_an_address_and_a_wrong_one_names_nothing():
    good = ["library", "create", "sound", "canvas", "making", "file", "activity", "news", "guide", "about", "report"]
    out = _run("router.js", f"""const good = {json.dumps(good)};
      const bad = ['', 'nope', 'asset', 'asset=../etc', 'asset=ABCDEFABCDEF', 'kit=', 'kit=a/b', 'constructor=x', '__proto__=x', 'asset=%'];
      {_log("{ round: good.map((g) => m.parseRoute(m.routeHash(g))), bad: bad.map(m.parseRoute), "
            "asset: m.parseRoute(m.routeHash('asset', 'aaaaaaaaaaaa')), canvas: m.parseRoute('#canvas=board-1') }")}""")
    assert out["round"] == [{"place": place, "id": None} for place in good]
    assert out["bad"] == [None] * len(out["bad"])
    assert out["asset"] == {"place": "asset", "id": "aaaaaaaaaaaa"} and out["canvas"] == {"place": "canvas", "id": "board-1"}


@needs_node
def test_the_rail_always_has_one_lit_item_that_is_on_it():
    html = (REPO / "viewer" / "studio.html").read_text(encoding="utf-8")
    on_rail = set(re.findall(r'data-go="(\w+)"', html.split('class="rail"')[1].split("</nav>")[0]))
    places = ["library", "create", "sound", "canvas", "making", "file", "activity", "news", "guide", "about", "report", "asset", "kit"]
    out = _run("router.js", _log(f"{json.dumps(places)}.map(m.railItem)"))
    assert set(out) <= on_rail
    assert dict(zip(places, out))["asset"] == "library" and dict(zip(places, out))["making"] == "create"


@needs_node
def test_the_studio_opens_on_the_run_then_the_library_then_create():
    out = _run("router.js", _log("[m.openingPlace({ running: 'model', count: 9 }), m.openingPlace({ count: 9 }), m.openingPlace({}), m.openingPlace()]"))
    assert out == ["making", "library", "create", "create"]


@needs_node
def test_the_colour_choice_is_kept_and_nonsense_or_a_blocked_browser_is_harmless():
    out = _run("theme.js", """
      const store = new Map(), storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
      const blocked = { getItem() { throw new Error('no'); }, setItem() { throw new Error('no'); }, removeItem() { throw new Error('no'); } };
      const root = { dataset: {} }, stage = { dataset: {} };
      const dark = [m.setTheme('dark', { root, storage }), root.dataset.theme, m.savedTheme(storage)];
      const back = [m.setTheme('', { root, storage }), root.dataset.theme ?? null, m.savedTheme(storage)];
      const odd = [m.setTheme('pink', { root, storage }), root.dataset.theme ?? null];
      const shut = [m.setTheme('light', { root, storage: blocked }), root.dataset.theme, m.savedTheme(blocked)];
      const round = []; let at = ''; do { round.push(at); at = m.setBackdrop(stage, m.nextBackdrop(at), storage); } while (at);
      console.log(JSON.stringify({ dark, back, odd, shut, round, words: round.map(m.backdropLabel), lost: m.nextBackdrop('pink') }));""")
    assert out["dark"] == ["dark", "dark", "dark"] and out["back"] == ["", None, ""] and out["odd"] == ["", None]
    assert out["shut"] == ["light", "light", ""]                      # it lasts until the page closes
    assert out["round"] == ["", "dark", "mid", "light"] and out["words"][0] == "Match the studio"
    assert out["lost"] == "dark"


def test_both_pages_put_the_saved_colours_on_before_the_first_paint():
    for page in ("studio.html", "setup.html"):
        head = (REPO / "viewer" / page).read_text(encoding="utf-8").split("</head>")[0]
        assert "localStorage" in head and "dataset.theme" in head, page
        assert "studio/base.css" in head, page


# ------------------------------------------------------------------ an asset's page

@needs_node
def test_an_asset_opens_on_its_furthest_step_and_each_step_shows_what_it_made():
    out = _run("step-view.js", f"""const a = {json.dumps([BARREL, KNIGHT, SHEET])};
      {_log("{ open: a.map(m.openingStep), strip: a.map((x) => m.stripSteps(x).map((s) => s.label)), "
            "views: ['picture', 'model', 'finished', 'rigged', 'animated'].map((s) => m.stepView(a[1], s)), "
            "notYet: m.stepView(a[0], 'rigged'), sheet: m.stepView(a[2], 'finished'), "
            "upload: m.stepView({ ...a[0], picture: null }, 'picture'), bare: m.stepView({ clips: [], props: [] }, 'model'), "
            "next: [m.nextAfter(a[0], 'finished')?.id ?? null, m.nextAfter(a[1], 'animated')] }")}""")
    assert out["open"] == ["finished", "animated", "finished"]
    assert out["strip"][2][-1] == "Split" and "Finish" in out["strip"][0]
    assert [v["show"] for v in out["views"]] == ["picture", "model", "model", "model", "moves"]
    assert out["views"][1]["file"] == "m/knight.glb"                  # the raw model stays one click away
    assert out["notYet"]["step"] == "finished"                        # a step not done shows what it would start from
    assert out["sheet"] == {"show": "props", "file": "s/axe.glb", "step": "finished"}
    assert out["upload"]["step"] == "model" and out["bare"]["show"] == "nothing"
    assert out["next"][1] is None


@needs_node
def test_a_step_run_knows_the_asset_it_began_from():
    out = _run("step-view.js", f"""const [barrel, knight] = {json.dumps([BARREL, KNIGHT])}, again = {{ ...knight, id: 'v2' }}, all = [again, knight, barrel];
      const from = (made, current) => m.startedFrom({{ made }}, all, current)?.id ?? null;
      console.log(JSON.stringify([from({{ rigged: 'r/knight.glb' }}, knight), from({{ rigged: 'r/knight.glb' }}, barrel),
        from({{ picture: 'p/barrel.png', back: null }}), from({{ model: 'gone.glb' }}, knight), from({{}}, knight), m.startedFrom({{ prompt: 'x' }}, all, knight)]));""")
    assert out == [KNIGHT["id"], "v2", BARREL["id"], None, None, None]


@needs_node
def test_download_says_what_it_gives():
    out = _run("step-view.js", _log("[m.downloadFor({ show: 'picture', file: 'p.png' }), m.downloadFor({ show: 'moves', file: 'w.glb' }), "
                                    "m.downloadFor(null), m.fileSummary({ triangles: 20000, bytes: 5 }, () => '6 MB'), m.fileSummary(null)]"))
    assert out == [{"file": "p.png", "label": "Download picture"}, {"file": "w.glb", "label": "Download GLB"}, None,
                   "20,000 triangles · 6 MB", ""]


# ------------------------------------------------------------------ the Library's cards

@needs_node
def test_a_card_links_to_its_asset_and_says_how_far_it_is():
    out = _run("gallery.js", f"""const [barrel, knight] = {json.dumps([BARREL, KNIGHT])};
      {_log("{ two: m.familyCard({ shown: barrel, members: [barrel, knight] }), one: m.familyCard({ shown: knight, members: [knight] }, { currentId: knight.id }), "
            "bare: m.cardThumb({ id: 'x' }), dots: [m.pips(barrel), m.pips(knight)].map((p) => p.split('done').length - 1) }")}""")
    assert 'href="#asset=aaaaaaaaaaaa"' in out["two"] and "2 versions" in out["two"]
    assert "barrel &lt;1&gt;" in out["two"] and "<1>" not in out["two"]          # a name is text, never markup
    assert "size=384" in out["two"]                                  # the small copy, not the full picture
    assert "versions" not in out["one"] and "Main version" in out["one"] and "data-last" in out["one"]
    assert "data-thumb-id" in out["bare"]
    assert out["dots"][0] < out["dots"][1] == 5


@needs_node
def test_an_empty_library_says_why_and_offers_one_thing_to_do():
    out = _run("gallery.js", _log("""{ first: m.emptyLibrary({ total: 0, filter: 'all', narrowed: false }),
        search: m.emptyLibrary({ total: 9, filter: 'all', narrowed: true }), props: m.emptyLibrary({ total: 9, filter: 'props', narrowed: false }),
        kits: m.emptyLibrary({ total: 9, filter: 'kits', narrowed: false }),
        on: [m.filtersOn(), m.filtersOn({ stage: 'model', starred: true }), m.filtersOn({ engine: 'pixal3d', showHidden: true, stage: 'x', starred: true })] }"""))
    assert "Make your first" in out["first"] and "Show everything" in out["search"]
    assert "No props yet" in out["props"] and "Make gear" in out["kits"]
    assert all(out[k].count("<a ") + out[k].count("<button") == 1 for k in ("first", "search", "props"))
    assert out["on"] == [0, 2, 4]


@needs_node
def test_the_thing_being_made_leads_the_library_and_a_kit_counts_its_gear():
    out = _run("gallery.js", f"""const run = {json.dumps(RUN)}, knight = {json.dumps(KNIGHT)};
      {_log("{ making: m.makingCard(run, (f) => '/output/' + f), none: m.makingCard(null), kit: m.kitCard({ id: 'k1', name: 'Guard', gear: [{}] }, knight), "
            "lost: m.kitCard({ id: 'k1', name: 'Guard', gear: [{}, {}] }, null), props: m.propCards([{ name: 'big_axe', file: 'x.glb' }]), "
            "versions: m.versionItems([knight, { ...knight, id: 'dddddddddddd', version: 3 }], knight.id, () => 'today') }")}""")
    assert 'href="#making"' in out["making"] and "/output/p/new.png" in out["making"] and "step 2 of 3" in out["making"]
    assert out["none"] == ""
    assert "1 piece of gear" in out["kit"] and "Character missing" in out["lost"] and "2 pieces" in out["lost"]
    assert "big axe" in out["props"]
    assert out["versions"].index("v3") < out["versions"].index("v1") and out["versions"].count('aria-current="true"') == 1


# ------------------------------------------------------------------ a run

@needs_node
def test_a_run_says_the_same_thing_everywhere_it_shows():
    out = _run("run-words.js", f"""const run = {json.dumps(RUN)}, now = 68000;
      const states = [{{}}, {{ stalled: true }}, {{ failed: true }}, {{ failed: true, cancelled: true }}, {{ finished: true, done: ['picture', 'model', 'finished'] }}].map((s) => ({{ ...run, ...s }}));
      {_log("{ clock: [0, 7000, 760000, 3723000, -5].map(m.clock), states: states.map(m.runState), line: m.runLine(run, now), "
            "titles: states.map((s) => m.tabTitle(s, now)), none: m.tabTitle(null), steps: states.map((s) => m.runSteps(s).map((x) => x.state)), end: m.runLine(states[4], now) }")}""")
    assert out["clock"] == ["0:00", "0:07", "12:40", "1:02:03", "0:00"]
    assert out["states"] == ["run", "stalled", "failed", "cancelled", "finished"]
    assert out["line"]["time"] == "1:07" and out["line"]["count"] == "Step 2 of 3" and out["line"]["percent"] is None
    assert out["titles"][0].startswith("1:07 ") and out["titles"][3] == "Cancelled · AssetFurnace" and out["none"] == "AssetFurnace"
    assert out["steps"] == [["done", "now", "later"]] * 2 + [["done", "stopped", "later"]] * 2 + [["done"] * 3]
    assert out["end"]["percent"] == 100 and out["end"]["count"] == "Step 3 of 3"


@needs_node
def test_the_browser_tab_names_the_place_you_are_on():
    """Leaving an asset used to leave its name on the tab."""
    places = ["library", "create", "sound", "canvas", "activity", "news", "guide", "about", "report"]
    out = _run("run-words.js", f"""const run = {json.dumps(RUN)}, over = {{ ...run, finished: true, done: ['picture', 'model', 'finished'] }}, now = 68000;
      {_log(f"{{ places: {json.dumps(places)}.map((p) => m.pageTitle(p)), asset: m.pageTitle('asset', {{ name: 'Barrel', run }}, now), kit: m.pageTitle('kit', {{ name: 'Knight kit' }}), "
            "file: m.pageTitle('file', { name: 'chair.glb' }), going: m.pageTitle('sound', { run }, now), ended: m.pageTitle('sound', { run: over }, now), "
            "own: m.pageTitle('making', { run: over }, now) }")}""")
    assert out["places"] == [f"{name} · AssetFurnace" for name in
                             ("Library", "Create", "Sound", "Canvas", "Activity", "News", "How to use", "About", "Report a bug")]
    assert [out["asset"], out["kit"], out["file"]] == [f"{name} · AssetFurnace" for name in ("Barrel", "Knight kit", "chair.glb")]
    assert out["going"].startswith("1:07 ")                       # a run that is going can be read from another tab
    assert out["ended"] == "Sound · AssetFurnace" and out["own"].startswith("Done")
    app = (REPO / "viewer" / "studio" / "app.js").read_text(encoding="utf-8")
    assert "document.title = pageTitle(next" in app.split("function showPlace(next) {")[1].split("\n}")[0]   # every place goes through here


@needs_node
def test_a_runs_page_offers_cancel_while_it_goes_and_a_way_on_when_it_stops():
    out = _run("run-panel.js", f"""const run = {json.dumps(RUN)}, failed = {{ ...run, failed: true, why: '<b>No memory</b>' }}, stopped = {{ ...run, cancelled: true, why: 'You stopped it.' }};
      {_log("{ going: m.runFoot(run), failed: m.runFoot(failed, { again: true }), kept: m.runFoot(failed, { kept: {} }), stopped: m.runFoot(stopped, { kept: {} }), "
            "back: m.runFoot({ ...failed, done: [] }, { again: true, kept: {} }), "
            "lost: m.runFoot(failed, { again: true, lost: '<button data-lost></button>' }), done: m.runFoot({ ...run, finished: true }), "
            "body: m.runBody(run), bad: m.runBody(failed), slow: m.runBody({ ...run, stalled: true }), strip: m.runStrip(run) }")}""")
    assert ">Cancel<" in out["going"] and "primary" not in out["going"]
    assert ">Try again<" in out["failed"] and ">Report this<" in out["failed"] and ">Copy details<" in out["failed"]
    assert "Try again" not in out["kept"] and "Open what is done" in out["kept"]
    assert "Back to it" in out["back"] and "what is done" not in out["back"]      # nothing was finished: back to where it began
    assert "data-lost" in out["lost"] and "Try again" not in out["lost"]
    assert "Report" not in out["stopped"] and "Report" not in out["done"]
    assert all(out[k].count('class="primary"') <= 1 for k in ("failed", "kept", "stopped", "lost", "done"))
    assert "&lt;b&gt;No memory" in out["bad"] and 'role="alert"' in out["bad"] and "data-runlog open" in out["bad"]
    assert "carries on" in out["body"] and "It may be stuck" in out["slow"] and "It may be stuck" not in out["body"]
    assert out["strip"].count("aria-current") == 1


# ------------------------------------------------------------------ the shared parts

@needs_node
def test_a_menu_opens_under_its_button_and_never_off_the_screen():
    out = _run("menus.js", """const screen = { width: 400, height: 600 }, size = { width: 200, height: 160 };
      const at = (left, top) => m.menuPlace({ left, right: left + 40, top, bottom: top + 30 }, size, screen);
      console.log(JSON.stringify({ under: at(20, 50), right: at(350, 50), low: at(20, 560), tall: m.menuPlace({ left: 0, right: 40, top: 300, bottom: 330 }, { width: 200, height: 580 }, screen),
        keys: [m.nextItem(0, 3, 'ArrowUp'), m.nextItem(2, 3, 'ArrowDown'), m.nextItem(1, 3, 'Home'), m.nextItem(0, 3, 'End'), m.nextItem(-1, 3, 'ArrowDown'), m.nextItem(0, 0, 'End')] }));""")
    assert out["under"] == {"top": 86, "left": 20}
    assert out["right"]["left"] == 190                               # lines up with the button's right edge
    assert out["low"]["top"] == 394                                  # over the button when there is no room under it
    assert out["tall"]["top"] == 12                                  # taller than either side: kept on the screen
    assert out["keys"] == [2, 0, 0, 2, 0, -1]


@needs_node
def test_the_picker_shows_each_picture_once_and_finds_by_every_word():
    assets = [KNIGHT, {**KNIGHT, "id": "x", "version": 2}, BARREL, {**BARREL, "id": "h", "picture": "p/h.png", "hidden": True}, {**BARREL, "id": "n", "picture": None}]
    out = _run("picker.js", f"""const a = {json.dumps(assets)};
      {_log("{ all: m.pictureChoices(a).map((x) => x.id), found: m.pictureChoices(a, '1 BARREL').map((x) => x.id), none: m.pictureChoices(null), "
            "html: m.choicesHtml([{ id: 'a', name: '<i>', picture: 'p.png' }, { id: 'b', name: 'b', note: 'Finished', model: 'm.glb' }], 'b'), empty: m.choicesHtml([]) }")}""")
    assert out["all"] == [KNIGHT["id"], BARREL["id"]] and out["found"] == [BARREL["id"]] and out["none"] == []
    assert "&lt;i&gt;" in out["html"] and 'data-kit-file="m.glb"' in out["html"] and "Finished" in out["html"]
    assert out["html"].count('aria-pressed="true"') == 1 and "Nothing matches" in out["empty"]


@needs_node
def test_the_grid_shows_on_a_dark_ground_and_on_a_light_one():
    url, three = (STUDIO / "floor.js").as_uri(), (REPO / "viewer" / "vendor" / "three.module.js").as_uri()
    program = f"""import {{ register }} from 'node:module';
      register('data:text/javascript,' + encodeURIComponent(`export async function resolve(s, c, n) {{
        return s === 'three' ? {{ url: {json.dumps(three)}, shortCircuit: true }} : n(s, c); }}`));
      const m = await import({json.dumps(url)});
      console.log(JSON.stringify([0.02, 0.2, 0.5, 0.95].map((g) => [g, m.gridInk(g)])));"""
    result = subprocess.run([NODE, "--input-type=module", "--eval", program], check=True, capture_output=True, text=True)
    for ground, ink in json.loads(result.stdout):
        assert 0 <= ink <= 1 and abs(ink - ground) > 0.15, ground


@needs_node
def test_two_fingers_zoom_the_board_where_they_are_and_a_chosen_box_comes_into_view():
    out = _run("canvas-view.js", """const view = { x: 0, y: 0, k: 1 }, p = (x, y) => ({ x, y });
      const zoomed = m.pinch(view, [p(100, 100), p(200, 100)], [p(50, 100), p(250, 100)]);
      const moved = m.pinch(view, [p(100, 100), p(200, 100)], [p(130, 90), p(230, 90)]);
      console.log(JSON.stringify({ zoomed, still: m.boardToScreen(zoomed, 150, 100), moved,
        seen: m.reveal(view, { x: 100, y: 100, w: 200, h: 100 }, 800, 600) === view,
        off: m.boardToScreen(m.reveal(view, { x: 900, y: 100, w: 200, h: 100 }, 800, 600), 900, 100),
        wide: m.boardToScreen(m.reveal(view, { x: 900, y: 100, w: 2000, h: 100 }, 800, 600), 900, 100) }));""")
    assert out["zoomed"]["k"] == 2 and out["still"] == {"x": 150, "y": 100}
    assert out["moved"] == {"x": 30, "y": -10, "k": 1}
    assert out["seen"] and out["off"]["x"] == 576 and out["wide"]["x"] == 24      # one too big starts at its left edge


@needs_node
def test_create_says_its_folded_choices_in_a_line_each():
    out = _run("create.js", """const s = (o) => ({ want: 'character', have: 'idea', hero: false, engine: 'pixal3d', keep: false, pic: { size: 1024, steps: 8 }, ...o });
      const all = ['picture', 'back', 'model', 'finished', 'rigged', 'animated'];
      console.log(JSON.stringify([m.choicesSummary(s({}), all, { move: 'Walk', engine: 'Best detail', picture: 'Quick pictures' }),
        m.choicesSummary(s({ hero: true, keep: true, backFile: {} }), all), m.choicesSummary(s({ want: 'prop' }), ['picture', 'model', 'finished'])]));""")
    assert out[0] == {"look": "Quick face · 1.8 m tall · Walk", "picture": "Quick pictures · 1024 px · 8 steps", "model": "Best detail · front and back"}
    assert out[1]["look"].startswith("Hero face") and out[1]["model"] == "your front and back · keep everything"
    assert out[2]["look"] == "its own size"


@needs_node
def test_an_engine_has_one_name_on_every_screen():
    """What it does, then whose it is: the same words in Create, the steps, the canvas and Setup."""
    out = _run("canvas-settings.js", _log("""[m.engineTitle('pixal3d', 'Pixal3D (C++/GGML)'), m.engineShort('pixal3d', 'Pixal3D (C++/GGML)'), m.engineTitle('new', 'New one (beta)'),
      m.pictureTitle('flux', 'FLUX.2 [klein] 4B'), m.pictureShort('flux', 'x'), m.pictureShort('new', 'New one (beta)')]"""))
    assert out == ["Best detail · Pixal3D", "Best detail", "New one", "Quick pictures · FLUX.2 [klein] 4B", "Quick pictures", "New one"]
    engines = [{"id": "pixal3d", "label": "Pixal3D (C++/GGML)", "license": "MIT"}, {"id": "sf3d", "label": "Stable Fast 3D", "license": "Stability"}]
    html = _run("steps.js", _log(f"m.stepBody('model', {{ picture: 'p.png', clips: [] }}, {{ engines: {json.dumps(engines)} }})"))
    assert ">Best detail · Pixal3D<" in html and ">Fastest, rough · Stable Fast 3D<" in html and "Licence: MIT." in html
    assert "C++" not in html


def test_every_icon_the_studio_asks_for_is_in_the_sheet():
    sheet = set(re.findall(r'<symbol id="([\w-]+)"', (STUDIO / "icons.svg").read_text(encoding="utf-8")))
    used = set()
    for path in [*STUDIO.glob("*.js"), REPO / "viewer" / "studio.html", REPO / "viewer" / "setup.html"]:
        text = path.read_text(encoding="utf-8")
        used |= set(re.findall(r"\bicon\('([\w-]+)'", text)) | set(re.findall(r"icons\.svg#([\w-]+)", text))
    assert used and not used - sheet, used - sheet


def test_every_screen_takes_its_colours_from_one_place():
    """base.css names the colours, for light and for dark. A screen's own file uses the names."""
    base = (STUDIO / "base.css").read_text(encoding="utf-8")
    named = set(re.findall(r"^\s*(--[\w-]+):", base, re.MULTILINE)) | set(re.findall(r"[;{]\s*(--[\w-]+):", base))
    for name in ("studio.css", "setup.css"):
        css = re.sub(r"/\*.*?\*/", "", (STUDIO / name).read_text(encoding="utf-8"), flags=re.DOTALL)
        own = set(re.findall(r"(--[\w-]+)\s*:", css))
        used = set(re.findall(r"var\((--[\w-]+)\)", css))         # one with a fallback may be set by a script
        assert used - own <= named, (name, used - own - named)
    assert "prefers-reduced-motion" in base and ":focus-visible" in base
    assert "http" not in re.sub(r"http://www\.w3\.org\S*", "", base)   # no font or file from another site


# ------------------------------------------------------------------ Setup

def _catalog():
    sys.path.insert(0, str(REPO / "viewer"))
    from backend_catalog import catalog_status
    return catalog_status(host="macos-arm64")


@needs_node
def test_setup_gives_every_part_a_plain_name_and_a_place():
    """From the real catalogue: nothing is left out, and nothing falls back to a maker's name."""
    catalog = _catalog()
    everything = {b["id"]: b for view in catalog["views"].values() for b in view}
    out = _run("setup-list.js", f"""const list = {json.dumps(list(everything.values()))};
      {_log("{ groups: m.setupGroups(list).map((g) => [g.id, g.items.map((b) => b.id)]), words: Object.fromEntries(list.map((b) => [b.id, m.setupWords(b)])) }")}""")
    placed = [i for _, items in out["groups"] for i in items]
    assert sorted(placed) == sorted(everything)
    assert [g for g, _ in out["groups"]] == ["image", "3d", "tool", "sound"]
    for backend, words in out["words"].items():
        assert words["model"], backend                              # known here: what it does, then whose it is
        assert words["line"].endswith(".") and len(words["line"]) < 110, backend


@needs_node
def test_setup_asks_before_it_fetches_and_names_what_from_where_and_how_big():
    catalog = _catalog()
    pixal = next(b for b in catalog["backends"] if b["id"] == "pixal3d")
    pixal = {**pixal, "action": "download", "state": "missing", "bytes_present": 0, "bytes_expected": 8 * 2**30, "setup_fetches_weights": True}
    out = _run("setup-list.js", f"""const b = {json.dumps(pixal)};
      {_log("{ fetch: m.downloadQuestion(b), here: m.downloadQuestion({ ...b, bytes_present: b.bytes_expected }), build: m.downloadQuestion({ ...b, action: 'build', build_present: false, setup_fetches_weights: false, human_expected: '8 GB' }), "
            "remove: m.removeQuestion({ ...b, bytes_present: 2 ** 31, bytes_removable: null }), again: m.rebuildQuestion({ ...b, rebuild_downloads: null }), swap: m.rebuildQuestion({ ...b, rebuild_downloads: '90 MB' }), "
            "sizes: [m.sizeWords(b), m.sizeWords({ ...b, bytes_present: 2 ** 30 }), m.sizeWords({ ...b, bytes_present: b.bytes_expected }), m.formatBytes(0), m.formatBytes(1536)] }")}""")
    assert "About 8.0 GB will be downloaded from Hugging Face" in out["fetch"]["text"]
    assert f"Licence: {pixal['license']['name']}" in out["fetch"]["text"] and out["fetch"]["yes"] == "Start the download"
    assert "already here" in out["here"]["text"] and "0 B" not in out["here"]["text"]
    assert "downloads no model files" in out["build"]["text"] and out["build"]["yes"] == "Start the build"
    assert "Type pixal3d to confirm" in out["remove"]["text"] and out["remove"]["danger"] and out["remove"]["yes"] == "Delete 2.0 GB"
    assert "downloads nothing" in out["again"]["text"] and "downloads 90 MB" in out["swap"]["text"]
    assert out["sizes"] == ["8.0 GB to download", "7.0 GB to download", "its files are here", "0 B", "2 KB"]


@needs_node
def test_setup_opens_with_what_you_have_or_the_first_thing_to_do():
    catalog = _catalog()
    mine = [{**b, "state": "missing", "bytes_present": 0} for b in catalog["backends"]]
    out = _run("setup-list.js", f"""const c = {json.dumps({**catalog, 'views': {}})}, mine = {json.dumps(mine)};
      const host = {{ ...c.host, any_backend_runs_here: true }}, say = (list, tab, h = host) => m.setupSummary({{ ...c, host: h, backends: list }}, tab ?? h.id);
      {_log("{ none: say(mine), part: say([{ ...mine[0], state: 'partial' }, ...mine.slice(1)]), some: say([{ ...mine[0], state: 'ready', bytes_present: 2 ** 30 }, ...mine.slice(1)]), "
            "other: say(mine, 'cuda'), nowhere: say(mine, null, { ...host, any_backend_runs_here: false }) }")}""")
    assert "Start here" in out["none"] and "Resume download" in out["part"]
    assert out["some"] == f"1 of {len(mine)} installed. 1.0 GB on this machine."
    assert out["other"].startswith("This is what runs on") and "nothing to install yet" in out["nowhere"]


@needs_node
def test_only_a_part_that_was_here_before_is_said_to_have_gone_missing():
    """The words come from the catalogue, so this reads them from there."""
    source = (REPO / "viewer" / "backend_catalog.py").read_text(encoding="utf-8")
    assert "was installed here and is no longer: " in source and "is not installed on this machine." in source
    out = _run("setup-list.js", _log("""[m.partGone({ action: 'build', build_hint: 'X was installed here and is no longer: a.so is missing.' }),
      m.partGone({ action: 'build', build_hint: 'X is not installed on this machine.' }), m.partGone({ action: 'none', build_hint: null })]"""))
    assert out == [True, False, False]


# ------------------------------------------------------------------ kits

@needs_node
def test_a_kit_step_can_be_made_again_a_few_times_at_once():
    out = _run("kit-pane.js", _log("m.againHtml('model', '<3D>')"))
    assert "1 more try<" in out and "4 more tries<" in out and "&lt;3D&gt;" in out
