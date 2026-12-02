from PIL import Image
import pytest

from photo_survey.evidence import ingest_photos,sha256,verify_manifest


def test_ingestion_preserves_originals_and_rejects_mutation_before_writing(tmp_path):
    source=tmp_path/"sample.jpg";Image.new("RGB",(1000,1200),"#8190a0").save(source)
    case=tmp_path/"case"
    first=ingest_photos([source],case,1000)
    second=ingest_photos([source],case,1000)
    assert first==second
    assert sha256(source)==sha256(case/"originals/sample.jpg")
    derived=sha256(case/"sfm-images/sample.jpg")
    with pytest.raises(ValueError,match="inputs differ"):
        ingest_photos([source],case,1200)
    assert sha256(case/"sfm-images/sample.jpg")==derived
    Image.new("RGB",(1000,1200),"red").save(source)
    with pytest.raises(ValueError,match="inputs differ"):
        ingest_photos([source],case,1000)
    assert verify_manifest(case)["input_signature"]==first["input_signature"]


def test_tampered_source_fails_verification(tmp_path):
    source=tmp_path/"sample.png";Image.new("RGB",(1000,1200),"blue").save(source)
    case=tmp_path/"case";ingest_photos([source],case,1000)
    (case/"originals/sample.png").write_bytes(b"changed")
    with pytest.raises(ValueError,match="hash mismatch"):
        verify_manifest(case)
