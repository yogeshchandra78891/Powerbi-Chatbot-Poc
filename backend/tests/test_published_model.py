from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pyarrow
import pytest

from app.services.metadata_service import MetadataService, normalize_published_schema
from app.services.powerbi_service import PowerBIService


def test_catalog_uses_published_schema_and_dataset_id(monkeypatch):
    streams = [
        pyarrow.table({"[Name]": ["Sales", "Product"]}),
        pyarrow.table({
            "[Table]": ["Sales", "Sales", "Product"],
            "[Name]": ["Sales Amount (USD)", "Payment Method", "Brand"],
            "[DataType]": ["String", "String", "String"],
        }),
        pyarrow.table({"[Table]": ["Sales"], "[Name]": ["Total Revenue"]}),
        pyarrow.table({
            "[FromTable]": ["Sales"], "[FromColumn]": ["ProductKey"],
            "[ToTable]": ["Product"], "[ToColumn]": ["Key"],
            "[IsActive]": [True], "[CrossFilteringBehavior]": ["OneDirection"],
        }),
    ]
    payload = BytesIO()
    for table in streams:
        with pyarrow.ipc.new_stream(payload, table.schema) as writer:
            writer.write_table(table)
    mock_post = Mock(return_value=Mock(status_code=200, ok=True, content=payload.getvalue()))
    monkeypatch.setattr("app.services.powerbi_service.requests.post", mock_post)

    powerbi = PowerBIService("configured-dataset", 10)
    metadata = normalize_published_schema("sales", powerbi.read_model_schema("test-token"))
    assert mock_post.call_args.args[0].endswith("/datasets/configured-dataset/executeDaxQueries")
    sales = metadata["tables"][0]
    assert sales["columns"][0] == {"name": "Sales Amount (USD)", "data_type": "string"}
    assert sales["measures"] == [{"name": "Total Revenue"}]
    assert metadata["relationships"][0]["ToTable"] == "Product"
    assert metadata["filter_mappings"]["payment_method"] == {"table": "Sales", "column": "Payment Method"}


def test_metadata_cache_does_not_share_schema_across_datasets():
    service = MetadataService(Path("unused"))
    first = Mock(dataset_id="first")
    first.read_model_schema.return_value = [[{"Name": "Sales"}], [], [], []]
    second = Mock(dataset_id="second")
    second.read_model_schema.return_value = [[{"Name": "Inventory"}], [], [], []]
    assert service.get_published_model("sales", first, "test-token")["tables"][0]["name"] == "Sales"
    assert service.get_published_model("sales", second, "test-token")["tables"][0]["name"] == "Inventory"
    service.get_published_model("sales", first, "test-token")
    first.read_model_schema.assert_called_once()


def test_arrow_error_rowset_is_rejected(monkeypatch):
    payload = BytesIO()
    table = pyarrow.table({"ErrorMessage": ["Test upstream error"]}).replace_schema_metadata({b"IsError": b"true"})
    with pyarrow.ipc.new_stream(payload, table.schema) as writer:
        writer.write_table(table)
    monkeypatch.setattr(
        "app.services.powerbi_service.requests.post",
        Mock(return_value=Mock(status_code=200, ok=True, content=payload.getvalue())),
    )
    with pytest.raises(ValueError, match="rejected the semantic model metadata"):
        PowerBIService("configured-dataset", 10).read_model_schema("test-token")
