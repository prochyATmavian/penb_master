"""Room matches must not depend on the typography of a particular scan."""
import unicodedata
from studio.room_areas import from_drawings


def page(label, area=17.96, use="windowed"):
    rooms = [dict(label=label, area_m2=area, use=use),
             dict(label="223 Chodba", area_m2=4.0, use="other")]
    return dict(filename="plan", page=1, room_schedules=[dict(storey=2, rooms=rooms)])


def test_same_rooms_on_different_scans():
    first = page("222 OBYTNÁ KUCHYNĚ")
    second = page(unicodedata.normalize("NFD", " 222  Obytná kuchyně "))
    result = from_drawings([first, second], [2])
    assert result["net_floor_area_m2"] == 21.96
    assert result["floors"][0]["rooms"] == 2
    assert result["floors"][0]["windowed_m2"] == 17.96
    uncertain = page("222 Obytná kuchyně", use="other")
    for pages in ([first, uncertain], [uncertain, first]):
        floor = from_drawings(pages, [2])["floors"][0]
        assert floor["net_m2"] == 21.96 and floor["windowed_m2"] == 0


def test_normalization_never_masks_real_conflicts():
    first = page("222 OBYTNÁ KUCHYNĚ")
    for changed in (page("222 Obytná kuchyně", area=17.95), page("222 Obytná kuchyně", use="shaft"),
                    page("224 Obytná kuchyně"), page("222 Obytna kuchyně")):
        assert from_drawings([first, changed], [2]) is None
    assert from_drawings([page("223 CHODBA")], [2]) is None
    assert from_drawings([page("   ")], [2]) is None
