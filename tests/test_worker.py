import worker.main as worker


class FakePipeline:
    def __init__(self):
        self.commands = []

    def xadd(self, stream, data):
        self.commands.append(("xadd", stream, data))
        return self

    def xack(self, stream, group, message_id):
        self.commands.append(("xack", stream, group, message_id))
        return self

    def execute(self):
        return self.commands


class FakeRedis:
    def __init__(self):
        self.pipe = FakePipeline()

    def pipeline(self, transaction=True):
        return self.pipe


def test_failed_job_is_retried():
    client = FakeRedis()

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": "0",
    }

    worker.handle_failed_job(
        client,
        "message-1",
        data,
        RuntimeError("Test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.QUEUE_NAME
    assert commands[0][2]["attempts"] == "1"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-1",
    )


def test_exhausted_job_is_moved_to_dlq(monkeypatch):
    client = FakeRedis()
    marked_scans = []

    monkeypatch.setattr(
        worker,
        "mark_scan_failed",
        lambda scan_id: marked_scans.append(scan_id),
    )

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": str(worker.MAX_RETRIES),
    }

    worker.handle_failed_job(
        client,
        "message-2",
        data,
        RuntimeError("Permanent test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.DLQ_NAME
    assert commands[0][2]["attempts"] == str(worker.MAX_RETRIES)
    assert commands[0][2]["error"] == "Permanent test error"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-2",
    )

    assert marked_scans == ["123"]
