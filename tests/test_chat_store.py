from app.core.chat_store import TITLE_LENGTH, Chat, ChatStore


def make(question, **values):
    chat = Chat.start(question)
    chat.entries = values.get("entries", [{"kind": "user", "text": question}])
    chat.messages = values.get("messages", [{"role": "user", "content": question}])

    return chat


def test_a_chat_survives_a_restart(tmp_path):
    chat = make("Größe of my disk? 💾")
    ChatStore(tmp_path).save(chat)
    store = ChatStore(tmp_path)

    assert [c.title for c in store.list()] == ["Größe of my disk? 💾"]
    assert store.load(chat.id) == chat


def test_the_latest_chat_comes_first(tmp_path):
    store = ChatStore(tmp_path)
    first, second = make("first"), make("second")
    first_time = "2026-01-01T10:00:00.000"
    store.save(second)
    store.save(first)
    store._summaries[second.id].updated = first_time

    assert [c.title for c in store.list()] == ["first", "second"]


def test_a_long_question_gives_a_short_title():
    title = Chat.start("Why does\n this   fail? " + "x" * 200).title

    assert title.startswith("Why does this fail? x")
    assert len(title) <= TITLE_LENGTH


def test_a_damaged_file_does_not_hide_the_others(tmp_path):
    ChatStore(tmp_path).save(make("good"))
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    (tmp_path / "wrong.json").write_text('{"title": 1}', encoding="utf-8")
    (tmp_path / "list.json").write_text("[]", encoding="utf-8")

    assert [c.title for c in ChatStore(tmp_path).list()] == ["good"]


def test_delete_removes_the_file(tmp_path):
    store = ChatStore(tmp_path)
    chat = make("secret")
    store.save(chat)
    store.delete(chat.id)

    assert store.list() == []
    assert store.load(chat.id) is None
    assert list(tmp_path.iterdir()) == []


def test_only_known_chats_are_read(tmp_path):
    folder = tmp_path / "chats"
    (tmp_path / "outside.json").write_text("{}", encoding="utf-8")

    assert ChatStore(folder).load("../outside") is None
