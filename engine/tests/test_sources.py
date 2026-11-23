from peeko_engine.sources import suggest_sources

ZONE = {"x": 0, "y": 0, "w": 0.5, "h": 0.5}
BIG = {"x": 0, "y": 0, "w": 1, "h": 1}


def item(name, type_, visible=True, rect=ZONE):
    return {"name": name, "type": type_, "visible": visible, "rect": rect}


def test_suggests_webcam_and_game_capture_by_type():
    items = [
        item("Alertes", "browser_source"),
        item("Ma tête", "dshow_input"),
        item("Écran", "monitor_capture", rect=BIG),
        item("Valorant", "game_capture"),
    ]
    assert suggest_sources(items) == {"camera": "Ma tête", "game": "Valorant"}


def test_falls_back_to_largest_screen_capture():
    items = [item("Webcam", "dshow_input"), item("Petit écran", "monitor_capture"), item("Grand écran", "monitor_capture", rect=BIG)]
    assert suggest_sources(items)["game"] == "Grand écran"


def test_ignores_hidden_or_offscreen_sources():
    items = [item("Cam cachée", "dshow_input", visible=False), item("Jeu", "game_capture", rect=None)]
    assert suggest_sources(items) == {"camera": None, "game": None}


def test_uses_names_when_types_are_unknown():
    items = [item("FaceCam NDI", "ndi_source"), item("Gameplay NDI", "ndi_source")]
    assert suggest_sources(items) == {"camera": "FaceCam NDI", "game": "Gameplay NDI"}


def test_camera_is_never_suggested_as_game():
    items = [item("Webcam capture", "dshow_input")]
    assert suggest_sources(items) == {"camera": "Webcam capture", "game": None}
