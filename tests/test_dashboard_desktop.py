"""Desktop Home overview must not weaken the phone / iOS Safari tab bar."""
from pathlib import Path

HTML = Path(__file__).resolve().parents[1] / "app" / "dashboard" / "static" / "atlas.html"


def _src() -> str:
    return HTML.read_text()


def test_phone_ios_safari_fixes_still_present():
    s = _src()
    assert 'viewport-fit=cover' in s
    assert "safe-area-inset-bottom" in s and "safe-area-inset-top" in s
    assert "--tab-total" in s and "--tab-raise" in s and "--tab-h" in s
    assert "padding-bottom:var(--tab-total)" in s
    assert "function pinTabbar()" in s
    assert "visualViewport" in s
    assert "position:fixed" in s
    assert 'class="tabbar"' in s
    assert "padding-bottom:var(--safe-b)" in s or "padding-bottom:var(--safe-b)" in s.replace(" ","")
    # Home raised button still exists for the phone tab bar
    assert "tabbar a.home" in s
    assert "-webkit-text-size-adjust:100%" in s
    assert "100dvh" in s


def test_tabbar_hidden_only_inside_desktop_media_query():
    s = _src()
    idx = s.find(".tabbar{display:none")
    assert idx != -1
    before = s[:idx]
    assert before.rfind("@media (min-width:1100px)") != -1
    # The hide must sit after the 1100px query opens, and before it would leak to phone CSS.
    last_mq = before.rfind("@media")
    assert "min-width:1100px" in before[last_mq:last_mq + 80]


def test_desktop_breakpoints_and_overview_hooks():
    s = _src()
    assert "@media (min-width:1100px)" in s
    assert "@media (min-width:1800px) and (min-height:1000px)" in s
    assert 'class="side"' in s
    assert 'id="card-status"' in s and 'id="card-fee"' in s and 'id="card-ovpos"' in s
    assert 'id="card-ovtr"' in s and 'id="card-pipe"' in s and 'id="card-runs"' in s
    assert "grid-template-areas:\"hero stack\"" in s or 'grid-template-areas:"hero stack"' in s
    assert "grid-area:team" in s and "grid-area:closed" in s
    assert "s3.tradingview.com/tv.js" in s and "new TradingView.widget" in s
    # Sidebar and extra Home cards stay hidden in the base (phone) CSS
    base = s.split("@media (min-width:1100px)")[0]
    assert ".side,.desk-top,#card-status,#card-fee,#card-ovpos,#card-ovtr{display:none}" in base
    assert 'id="side-status"' in s
    assert "isDesk()" in s


def test_pin_tabbar_is_a_no_op_on_desktop():
    s = _src()
    assert "if(isDesk()){el.style.bottom=\"\";return;}" in s
    assert "window.innerHeight-vv.height-vv.offsetTop" in s
