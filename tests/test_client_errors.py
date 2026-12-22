"""A refusal can name the client's own error; every other failure stays general."""
import pytest

from feature_kit import Kit
from idoly_local.client_errors import ClientError, ClientRefusal
from idoly_local.feature_context import Feature
from idoly_local.rpc import RpcCode, RpcFailure

PATH = "/api.Item/Sell"


def test_only_stated_parts_become_metadata():
    refusal = ClientRefusal(RpcCode.FAILED_PRECONDITION, "log text", 3014)
    assert isinstance(refusal, RpcFailure) and refusal.metadata == (("x-error-code", "3014"),)
    refusal = ClientRefusal(RpcCode.NOT_FOUND, "log text", ClientError.LIVE_RESULT_NOT_FOUND, action="none", message="없음")
    assert refusal.metadata == (("x-error-code", "3019"), ("x-error-action", "none"),
                                ("x-error-message-bin", "없음".encode()))
    for error, action in ((1, ""), (3014, "close")):
        with pytest.raises(ValueError):
            ClientRefusal(RpcCode.FAILED_PRECONDITION, "", error, action=action)


@pytest.mark.parametrize("failure,metadata", [
    (ClientRefusal(RpcCode.FAILED_PRECONDITION, "stale", ClientError.MARKET_ITEM_EXPIRED), (("x-error-code", "3013"),)),
    (RpcFailure(RpcCode.FAILED_PRECONDITION, "plain"), ())])
def test_the_application_passes_a_feature_refusal_to_the_transport(tmp_path, failure, metadata):
    kit = Kit(tmp_path)

    class Refuses(Feature):
        def handle(self, path, plain, request_id):
            return self.context.mutate(path, plain, self.refuse)

        def refuse(self, tx):
            tx.snapshot.user.name = "lost"
            raise failure
    app = kit.application()
    app.features.context.features = (Refuses(app.features.context),)
    before = kit.state.snapshot("player")
    with pytest.raises(RpcFailure) as refused:
        kit.send(app, PATH)
    assert refused.value.details == failure.details and kit.error_metadata == metadata
    assert kit.state.snapshot("player") == before
