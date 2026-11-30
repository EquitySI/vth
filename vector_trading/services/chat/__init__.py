"""Chat service package for interacting with coding agent CLI harnesses."""

from vector_trading.services.chat.drivers import ListResult, SendRequest
from vector_trading.services.chat.harnesses import (
    LOGIN_HINTS,
    ChatConfig,
    HarnessConfig,
    HarnessInfo,
    get_chat_dir,
    get_config_path,
    get_db_path,
    get_driver,
    get_status_path,
    list_harnesses,
    load_config,
    load_turns,
    record_turn,
    save_config,
    turn_message,
    update_harness_config,
)
from vector_trading.services.chat.modelcache import (
    DEFAULT_CACHE_TTL,
    get_model_cache_path,
    load_cached,
    make_cache_key,
    save_cached,
)
from vector_trading.services.chat.store import ChatStore, Message, Session

__all__ = [
    "DEFAULT_CACHE_TTL",
    "LOGIN_HINTS",
    "ChatConfig",
    "ChatStore",
    "HarnessConfig",
    "HarnessInfo",
    "ListResult",
    "Message",
    "SendRequest",
    "Session",
    "get_chat_dir",
    "get_config_path",
    "get_db_path",
    "get_driver",
    "get_model_cache_path",
    "get_status_path",
    "list_harnesses",
    "load_cached",
    "load_config",
    "load_turns",
    "make_cache_key",
    "record_turn",
    "save_cached",
    "save_config",
    "turn_message",
    "update_harness_config",
]
