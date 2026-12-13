from hashlib import sha256
from uuid import uuid4

import pytest

from air_command.attachments import Attachment, Files
from air_command.state import Target


@pytest.mark.asyncio
async def test_upload_verifies_bytes_and_is_scoped_to_the_target_and_thread(tmp_path):
    files = Files(tmp_path)
    target = Target(
        id=uuid4(),
        label="Build host",
        alias="build",
        provider="codex",
        account="coder",
        hostname="build-host",
        version="1",
    )
    content = b"read-only fixture"
    digest = sha256(content).hexdigest()
    attachment = Attachment(filename="fixture.txt", hash=digest)

    async def stream(bytes_):
        yield bytes_

    with pytest.raises(ValueError, match="do not match"):
        await files.put(target, "thread", digest, stream(b"other bytes"))
    assert list(files.directory(target.id, "thread").iterdir()) == []
    await files.put(target, "thread", digest, stream(content))
    [(path, stored)] = files.bind(target, "thread", [attachment])
    assert (path.read_bytes(), stored) == (content, attachment)
    for source, thread in (
        (target, "different"),
        (target.model_copy(update={"id": uuid4()}), "thread"),
    ):
        with pytest.raises(ValueError, match="before sending"):
            files.bind(source, thread, [attachment])
