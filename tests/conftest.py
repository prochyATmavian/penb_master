import pytest


@pytest.fixture
def refresh_archived_penb_inputs():
    """Replay fixed synthetic declarations through today's intake in test stores."""
    from backend import penb

    def refresh(document):
        archived = document.penb
        request = penb.Configuration.model_validate({
            'revision': document.revision,
            'engine': archived['engine'],
            'goal_enabled': archived['goal_enabled'],
            'inputs': archived['inputs'],
        })
        return penb.save_inputs(document, request)

    return refresh
