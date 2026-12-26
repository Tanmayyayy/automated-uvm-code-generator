import pytest

from uvmgen.regions import RegionError, fill, split, write_files


def make(outside="v1", model="    // write here\n", name="model"):
    return (f"class sb; // {outside}\n"
            f"    // uvmgen user begin: {name}\n{model}    // uvmgen user end\nendclass\n")


@pytest.fixture
def folder(tmp_path):
    write_files(tmp_path, {"tb/sb.svh": make()})
    return tmp_path


def edit(folder, old, new):
    path = folder / "tb/sb.svh"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    return path


def test_split_and_fill():
    outside, regions = split(make())
    assert regions == {"model": "    // write here\n"}
    assert "write here" not in outside
    assert fill(make(), {"model": "    x;\n"}) == make(model="    x;\n")


def test_same_input_changes_nothing(folder):
    report = write_files(folder, {"tb/sb.svh": make()})
    assert (report.written, report.unchanged, report.kept) == ([], ["tb/sb.svh"], [])


def test_keeps_the_region_and_updates_the_rest(folder):
    path = edit(folder, "// write here", "my_model();")
    report = write_files(folder, {"tb/sb.svh": make("v2")})
    assert path.read_text() == make("v2", "    my_model();\n")
    assert report.kept == ["tb/sb.svh: model"]
    # And again, because the manifest is new now.
    write_files(folder, {"tb/sb.svh": make("v3")})
    assert path.read_text() == make("v3", "    my_model();\n")


def test_an_untouched_region_gets_the_new_default(folder):
    write_files(folder, {"tb/sb.svh": make(model="    // new hint\n")})
    assert (folder / "tb/sb.svh").read_text() == make(model="    // new hint\n")


def test_an_emptied_region_stays_empty(folder):
    path = edit(folder, "    // write here\n", "")
    write_files(folder, {"tb/sb.svh": make("v2")})
    assert path.read_text() == make("v2", "")


def test_edit_outside_a_region_stops_everything(folder):
    path = edit(folder, "endclass", "int mine;\nendclass")
    before = path.read_text()
    with pytest.raises(RegionError, match="outside the user regions"):
        write_files(folder, {"a.sv": "new\n", "tb/sb.svh": make("v2")})
    assert path.read_text() == before
    assert not (folder / "a.sv").exists()


def test_force_keeps_backups_and_regions(folder):
    path = edit(folder, "// write here", "my_model();")
    for number in (1, 2):
        edit(folder, "endclass", f"int mine{number};\nendclass")
        write_files(folder, {"tb/sb.svh": make("v2")}, force=True)
        assert path.read_text() == make("v2", "    my_model();\n")
    assert "int mine1;" in (folder / "tb/sb.svh.bak").read_text()
    assert "int mine2;" in (folder / "tb/sb.svh.bak2").read_text()


def test_code_in_a_region_that_is_gone(folder):
    edit(folder, "// write here", "my_model();")
    with pytest.raises(RegionError, match="region 'model'"):
        write_files(folder, {"tb/sb.svh": make(name="other")})


@pytest.mark.parametrize("old, new", [
    ("    // uvmgen user end\n", ""),
    ("    // uvmgen user begin: model\n", ""),
    ("    // write here\n", "    // uvmgen user begin: model\n"),
])
def test_broken_markers_stop(folder, old, new):
    path = edit(folder, old, new)
    before = path.read_text()
    with pytest.raises(RegionError):
        write_files(folder, {"tb/sb.svh": make("v2")})
    assert path.read_text() == before


def test_without_a_manifest_every_difference_counts_as_an_edit(folder):
    path = edit(folder, "// write here", "my_model();")
    (folder / ".uvmgen.json").unlink()
    write_files(folder, {"tb/sb.svh": make()})
    assert "my_model();" in path.read_text()
    (folder / ".uvmgen.json").unlink()
    with pytest.raises(RegionError, match="outside"):
        write_files(folder, {"tb/sb.svh": make("v2")})


def test_windows_line_endings_are_not_an_edit(folder):
    path = folder / "tb/sb.svh"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    write_files(folder, {"tb/sb.svh": make("v2")})
    assert path.read_text() == make("v2")


def test_reports_files_that_are_left_over(folder):
    report = write_files(folder, {"other.sv": "x\n"})
    assert report.leftover == ["tb/sb.svh"]
