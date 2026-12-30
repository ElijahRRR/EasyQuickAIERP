"""接口收发的数据模型的公共底子：Python 里用下划线，JSON 里用驼峰，和网页一致。"""

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from server.core.errors import BadForm


class Model(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, str_strip_whitespace=True, extra="forbid"
    )


def read_form[T: BaseModel](kind: type[T], data: Any) -> T:
    """把人填的内容读成 kind。填得不对就告诉他是哪一项。

    只给人填的用。程序自己拼的东西直接用 kind(...)：拼错了是程序的错，要报“出错了”，
    不能怪人填得不对。
    """
    try:
        return kind.model_validate(data)
    except ValidationError as e:
        raise BadForm(e.errors()) from e
