from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


class User(BaseModel):
    id: int = Field(gt=0, lt=2**63)
    is_bot: bool = False
    first_name: str = Field(default="", max_length=256)
    language_code: str | None = Field(default=None, max_length=32)


class Chat(BaseModel):
    id: int
    type: str


class TelegramFile(BaseModel):
    file_id: str = Field(min_length=1, max_length=512)
    file_size: int | None = Field(default=None, gt=0)


class Voice(TelegramFile):
    duration: int = Field(ge=0)


class Location(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class Message(BaseModel):
    sender: User | None = Field(default=None, alias="from")
    chat: Chat
    text: str | None = Field(default=None, max_length=4096)
    voice: Voice | None = None
    photo: list[TelegramFile] = Field(default_factory=list, max_length=12)
    location: Location | None = None


class Callback(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    sender: User = Field(alias="from")
    message: Message | None = None
    data: str | None = Field(default=None, max_length=64)


class Update(BaseModel):
    update_id: int = Field(ge=0, lt=2**63)
    message: Message | None = None
    callback_query: Callback | None = None


@dataclass(frozen=True)
class Input:
    update_id: int
    sender: User
    text: str | None = None
    callback: str | None = None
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
        return Input(update.update_id, sender, callback=callback.data)
    return Input(
        update.update_id,
        sender,
        text=message.text,
        voice=message.voice,
        photo=message.photo[-1] if message.photo else None,
        location=message.location,
    )


class Button(BaseModel):
    text: str
    callback_data: str = Field(max_length=64)


class Keyboard(BaseModel):
    inline_keyboard: list[list[Button]]


class Prompt(BaseModel):
    method: Literal["sendMessage"] = "sendMessage"
    chat_id: int
    text: str = Field(max_length=4096)
    reply_markup: Keyboard | None = None
