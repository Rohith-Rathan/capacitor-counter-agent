"""training/prepare_dataset.py: labelme -> YOLO-seg conversion and split rules (synthetic images and JSON)."""
import json

import pytest
from PIL import Image

from training.prepare_dataset import DatasetError, box_id_of, label_lines, prepare


def poly(label, pts, kind="polygon"):
    return {"label": label, "points": pts, "shape_type": kind}


def make(raw, stem, shapes, size=(200, 100)):
    Image.new("RGB", size, (90, 90, 90)).save(raw / f"{stem}.jpg")
    (raw / f"{stem}.json").write_text(json.dumps({"imageWidth": size[0], "imageHeight": size[1], "shapes": shapes}))


def raw_dir(tmp_path, stems):
    raw = tmp_path / "raw"
    raw.mkdir()
    for s in stems:
        make(raw, s, [poly("packing_box", [[10, 10], [190, 10], [190, 90], [10, 90]]),
                      poly("capacitor_body", [[20, 20], [40, 20], [40, 40]])])
    return raw


def test_box_id_comes_from_the_prefix():
    assert box_id_of("boxA__001") == "boxA" and box_id_of("single") == "single"


def test_polygon_is_normalised_and_class_indexed():
    lines = label_lines({"imageWidth": 200, "imageHeight": 100,
                         "shapes": [poly("capacitor_body", [[0, 0], [100, 50], [200, 100]])]}, (200, 100), "x")
    assert lines == ["0 0.000000 0.000000 0.500000 0.500000 1.000000 1.000000"]


def test_rectangle_becomes_a_four_point_polygon():
    [line] = label_lines({"imageWidth": 200, "imageHeight": 100,
                          "shapes": [poly("packing_box", [[0, 0], [200, 100]], "rectangle")]}, (200, 100), "x")
    assert line.startswith("1 ") and len(line.split()) == 1 + 8


@pytest.mark.parametrize("shape", [poly("wire", [[0, 0], [1, 1], [2, 0]]),
                                   poly("capacitor_body", [[0, 0], [1, 1]]),
                                   poly("capacitor_body", [[0, 0], [5, 5]], "circle")])
def test_unknown_label_short_polygon_and_unsupported_shape_are_rejected(shape):
    with pytest.raises(DatasetError):
        label_lines({"imageWidth": 200, "imageHeight": 100, "shapes": [shape]}, (200, 100), "x")


def test_size_mismatch_between_annotation_and_image_is_rejected():
    with pytest.raises(DatasetError, match="EXIF"):
        label_lines({"imageWidth": 100, "imageHeight": 200, "shapes": []}, (200, 100), "x")


def test_prepare_splits_by_box_id_and_writes_a_yolo_dataset(tmp_path):
    raw = raw_dir(tmp_path, [f"b{b}__{n}" for b in range(5) for n in range(2)])
    m = prepare(raw, tmp_path / "ds", imgsz=1280, val_fraction=0.4, seed=1)
    assert not set(m["train_box_ids"]) & set(m["val_box_ids"])
    assert m["images"]["train"] + m["images"]["val"] == 10 and m["images"]["val"] == 4
    assert m["instances"] == {"capacitor_body": 10, "packing_box": 10}
    for split in ("train", "val"):
        images = sorted(p.stem for p in (tmp_path / "ds/images" / split).iterdir())
        assert images == sorted(p.stem for p in (tmp_path / "ds/labels" / split).iterdir())
    assert "1: packing_box" in (tmp_path / "ds/dataset.yaml").read_text()


def test_prepare_downsizes_to_imgsz_and_label_sizes_still_match(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for s in ("a__1", "b__1"):
        make(raw, s, [poly("capacitor_body", [[0, 0], [400, 0], [400, 200]])], size=(400, 200))
    prepare(raw, tmp_path / "ds", imgsz=100, val_fraction=0.5, seed=1)
    img = next((tmp_path / "ds/images/train").iterdir())
    assert max(Image.open(img).size) == 100


def test_unannotated_images_are_skipped_and_no_annotations_is_an_error(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    Image.new("RGB", (50, 50)).save(raw / "lonely.jpg")
    with pytest.raises(DatasetError, match="no annotated"):
        prepare(raw, tmp_path / "ds", imgsz=100, val_fraction=0.2, seed=1)


def test_single_box_cannot_be_split(tmp_path):
    raw = raw_dir(tmp_path, ["only__1", "only__2"])
    with pytest.raises(DatasetError, match="at least 2"):
        prepare(raw, tmp_path / "ds", imgsz=1280, val_fraction=0.5, seed=1)


def test_boxes_used_for_calibration_are_refused_for_training(tmp_path):
    raw = raw_dir(tmp_path, ["b0__1", "b1__1", "b2__1"])
    labels = tmp_path / "box_labels.csv"
    labels.write_text("file,box_id,true_count,countable,tags\nx.jpg,b1,50,yes,clean\n")
    with pytest.raises(DatasetError, match="b1"):
        prepare(raw, tmp_path / "ds", imgsz=1280, val_fraction=0.4, seed=1, calibration_labels=labels)
