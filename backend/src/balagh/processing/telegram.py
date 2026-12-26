from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

DatabaseText = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]


class User(BaseModel):
    id: int = Field(gt=0, lt=2**63, strict=True)
    is_bot: bool = False
    first_name: DatabaseText = Field(default="", max_length=256)
    language_code: DatabaseText | None = Field(default=None, max_length=32)


class Chat(BaseModel):
    id: int = Field(strict=True)
    type: str


class TelegramFile(BaseModel):
    file_id: DatabaseText = Field(min_length=1, max_length=512)
    file_size: int | None = Field(default=None, gt=0)


class Voice(TelegramFile):
    duration: int = Field(ge=0)


class Location(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class Message(BaseModel):
    sender: User | None = Field(default=None, alias="from")
    message_id: int | None = Field(default=None, gt=0, strict=True)
    chat: Chat
    text: DatabaseText | None = Field(default=None, max_length=4096)
    voice: Voice | None = None
    photo: list[TelegramFile] = Field(default_factory=list, max_length=12)
    location: Location | None = None


class Callback(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    sender: User = Field(alias="from")
    message: Message | None = None
    data: DatabaseText | None = Field(default=None, max_length=64)


class Update(BaseModel):
    update_id: int = Field(ge=0, lt=2**63, strict=True)
    message: Message | None = None
    callback_query: Callback | None = None


@dataclass(frozen=True)
class Input:
    update_id: int
    sender: User
    text: str | None = None
    callback: str | None = None
    callback_message: int | None = None
    voice: Voice | None = None
    photo: TelegramFile | None = None
    location: Location | None = None


def private_input(update: Update) -> Input | None:
    callback = update.callback_query
    message = callback.message if callback else update.message
    sender = callback.sender if callback else message.sender if message else None
    if (
        message is None
        or sender is None
        or sender.is_bot
        or message.chat.type != "private"
        or message.chat.id != sender.id
    ):
        return None
    if callback:
        return Input(
            update.update_id, sender, callback=callback.data, callback_message=message.message_id
        )
    return Input(
        update.update_id,
        sender,
        text=message.text,
        voice=message.voice,
        photo=message.photo[-1] if message.photo else None,
        location=message.location,
    )


class Button(BaseModel):
    web_app: dict[str, str] | None = None
    text: str
    callback_data: str | None = Field(default=None, max_length=64)
    url: str | None = None


class Keyboard(BaseModel):
    inline_keyboard: list[list[Button]]


class LocationButton(BaseModel):
    text: str
    request_location: Literal[True] = True


class LocationKeyboard(BaseModel):
    keyboard: list[list[LocationButton]]
    resize_keyboard: Literal[True] = True
    one_time_keyboard: Literal[True] = True


class TextEntity(BaseModel):
    type: Literal["bold", "blockquote", "code"]
    offset: int
    length: int


class Prompt(BaseModel):
    method: Literal["sendMessage", "editMessageText"] = "sendMessage"
    chat_id: int
    message_id: int | None = None
    text: str = Field(max_length=4096)
    reply_markup: Keyboard | LocationKeyboard | None = None
    entities: list[TextEntity] | None = None
