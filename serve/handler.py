"""The HTTP server and its request handler: routes, authentication, CORS and streaming."""
from __future__ import annotations

from contextlib import ExitStack, closing
import io
import itertools
import json
import math
import os
import shutil
import re
import secrets
import select
import socket
import sys
import threading
import uuid
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.parse
from pathlib import Path
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, unquote, urlsplit

from serve.api import responses as responses_api
from serve.api.responses import error_body as responses_error_body
from tadamoo import calltag, exec_level, nextsteps, persistence, selflimits, side_uses
from tadamoo import telegram as tg
from tadamoo import permission_level
from tadamoo.permission_level import PermissionLevelError, PermissionLevels
from serve import ROOT, web_files, a2a_api, outbox_api, a2a_server, voice_rag_api, benchrun, billion_context, canary_api, catalog, chatctx, checkpoints_api, downloads, engine_host, external_agent, hardware, heavy_api, heavy_forward, engine_install, engines, loader, llamacpp_api, loader_api, media_api, model_list, modelbench, netwatch_api, models, profiles, rea_api, settings, technical, vram_api, voice_api, voice_avatar_ensure, voice_compat, voice_loader, voice_service, voice_settings
from tadamoo.learn import manager as learn_manager
from serve import origin_guard, voice_avatar, voice_engines_jobs, voice_stt_web, voice_calls, voice_connector, voice_gateway_relay, voice_phone_call, voice_zonos3
from serve import monitor, voice_clone_sample
from serve import health_store
from serve.api.families import unimplemented_family
from serve import gui_editor, setup_api
from serve import lang as lang_mod
from serve.config import PENALTY_WINDOW_MAX, RUNNING_MAX, _num, checked_sampling
from serve.engine.vision import VISION_MODES
from serve.api.anthropic import anthropic_collect, anthropic_events
from serve.engine.errors import ClientGone, EngineDied, EngineError, EngineStarting, EngineStuck, GpuBusy, ModelBusy
from serve.adapted import base_of, on_replica
from serve.api.documents import sources as document_sources
from serve.engine.errors import (ClientGone, EngineDied, EngineError, EngineStarting, EngineStuck, GpuBusy, ModelBusy,
                                 ModelUnavailable, QueueFull, QueueTimeout, ServerPaused, ServerStarting)
from serve.engine.process import WakeEvent
from serve.api.grammar import GBNF_MAX_GROUP_DEPTH, REQUEST_KEY as GRAMMAR_KEY, gbnf_group_depth
from serve.api.logprobs import REQUEST_KEY as LOGPROBS_KEY, checked as checked_logprobs
from serve.live import AnswerNowRefused, LiveRequests
from serve.api.documents import sources as document_sources
from serve.api.logit_bias import REQUEST_KEY as BIAS_KEY, add_end_turn, checked as checked_bias
from serve.frontend import anthropic_to_messages, forced_call, media_of
from serve.api.longform import long_answer_chunks, long_collect, long_request
from serve.api.openapi import docs_page, spec as openapi_spec
from serve.api.openai import (checked_n, checked_return_progress, checked_stream_options, finish_reason, openai_chunks,
                              openai_collect, retry_messages, structured_retries, structured_retry_chunks)
from serve.api.responses import ResponsesError
from serve.prompt import CTX_SLACK, ContextOverflow, PromptText, primed, replace_surrogates
from serve.security import frame_ancestors, key_matches
from serve.service import Service, _debug_req
from serve.session_dates import session_date_kw
from serve.service_core import LOG_FIRST_LINES, LOG_MAX_LINES, QUEUE_BEAT_S
from serve.router import POOL_PREFIX_CHARS, Router
from serve import handler_body

from serve.handler_body import HTTP_HEAD_S, BadBody, BodyInputStream, JSON_MAX_DEPTH, _json_depth
from serve.handler_body import _checked_max_tokens
from serve.protocol import InputStream, StreamingInput
from serve.startup import RETRY_AFTER_S
from serve.api.structured import StructuredOutputError, anthropic_format, check_format, json_validator
from serve.util.redact import LEVELS as MASK_LEVELS, ExportMask, clean_words
from serve import mdexport
from serve.util.reqlog import RequestLog, export_jsonl, export_text
from serve import alerts as alerts_mod, inference_api, inference_profiles, plans as plans_mod, smarthome_api, userdata
from serve import review as review_mod
from serve.agent_runs import AgentRunner, RunBusy, RunError
from tadamoo.browser import BrowserPrefs
from tadamoo.computer import ComputerPrefs
from serve import computer_api
from tadamoo.rule_of_two import RuleOfTwoPrefs
from serve.allow_rules import AllowRules
from tadamoo.payments_broker import PaymentsBroker
from tadamoo.waiver.dossier import sntp_offset
from tadamoo.vault import Vault, VaultError
from serve.agent_sessions import NotesAsked, TOKEN_HEADER, SessionManager
from serve.target_api import TargetManager
from tadamoo.target import TargetError
from serve.files_api import FilesApi, FilesError
from serve.projects import ProjectStore
from serve.chat_folders import ChatFolderStore, FolderError
from serve.remote import KEY_TTL_DAYS, MODE_ORDER, ApiKeys, Installer, RemoteAccess, tailscale_peers, tailscale_status, tailscale_up
from serve.connectors_api import ConnectorError, ConnectorsApi
from tadamoo.capabilities import catalogue_plugins
from serve.connectors_install import ConnectorInstaller
from serve.contacts_api import ContactsApi, ContactsError
from tadamoo.contacts import ContactStore
from tadamoo.connectors.providers import Providers
from serve.personal_skills_api import PersonalSkillsApi
from serve import import_api, register_api, skills_api
from tadamoo.rag.backends import vault_password
from tadamoo.importer import Importer, Spaces
from tadamoo.skillmanager import SkillManager
from tadamoo.skillmanager.jobs import Jobs
from tadamoo.forget import Forgetter
from tadamoo.diary import Diary, DiaryError
from tadamoo.personal_memory import PersonalMemory, PersonalMemoryError
from serve.lessons_api import LessonsApi, LessonsError
from serve.learned_api import LearnedApi, LearnedError
from serve.bench_api import ACTIONS as BENCH_ACTIONS, BenchApi, BenchApiError
from serve.memories_api import MemoriesApi
from serve import export_api, traces_api
from serve.exportdoc import ExportError
from serve.diary_api import DiaryApi
from serve.diary_worker import DiaryWorker
from serve.memory_worker import MemoryWorker, gpu_free
from tadamoo.personal_skills.store import SkillError
from serve.routines_api import RoutinesApi
from tadamoo.scheduler import RoutineError
from serve.wallet_api import WalletApi, WalletError
from serve.websearch_api import WebSearchApi, WebSearchError
from serve.telegram_service import TelegramService, TelegramServiceError
from serve.persona_learning_worker import PersonaLearningWorker
from serve.personas_api import PersonasApi
from serve.rag_api import RagApi, upload_limit
from serve.rag_jobs import Jobs as RagJobs
from serve.rag_sync_api import attention as rag_attention
from tadamoo.rag import RagError, RagStore
from tadamoo.personas import PersonaError, PersonaStore
from tadamoo.context_patterns import catalog as context_patterns_catalog
from serve.capabilities_api import CapabilityApi, CapabilityError
from serve import netaddr
from serve.mcp_apps_api import AppsApi, AppsApiError
from serve.intake_prefs import IntakeError, IntakePrefs
from tadamoo.roles import CODING_ROLE, ROLE_IDS
from serve.coding_prefs import CodingError, CodingPrefs
from serve import sessions_move, tab_editor
from serve.file_owners import FileOwners, OwnersError
from tadamoo.file_owners import FILE as FILE_OWNERS_FILE
from serve.gate_prefs import GateError, GatePrefs
from serve.terminal_prefs import TerminalError, TerminalPrefs
from tadamoo.llm.usage import UsageLog
from serve.knowledge_prefs import KnowledgeError, KnowledgePrefs, check_wiki, clean_url
from serve.llm_api import LlmApi, LlmError
from serve.mcp_auth_api import McpAuthApi, McpAuthError, result_page
from serve.approvals import ApprovalBoard, ApprovalError
from serve import actions as actions_mod
from serve import network_api
from serve import server_key
from serve.changes import ChangeJournal
from tadamoo.taskboard import TaskBoard
_CHANGES = ChangeJournal(userdata.path("journal"))      # runtime state lives in the user's data folder, not in the assets
_APPROVALS = ApprovalBoard()
_ACTIONS = None                                        # the one list of what waits for the person (serve/actions.py)
_RUNNER = None                                        # made on first use: it needs this server's address
PICTURE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "svg": "image/svg+xml"}      # what a file of the folder may be shown as
_SESSIONS = None                                      # the Chat's conversations with the agent, made on first use
_TARGETS = None                                       # the Target Loop of those conversations, made on first use
_PROJECTS = None                                      # the folders of the Agentic coding tab, made on first use
_CHAT_FOLDERS = None                                  # the Chat tab's own folders, made on first use
_INSTALLER = Installer()                              # installs Tailscale when the person asks
_ROUTINES = None                                      # the agent's recurring routines, made with the conversations or on first use
_PSKILLS = None                                       # the person's personal skills, made on first use
_FILE_OWNERS = None                                    # which conversation owns a shared file, made on first use
_PERSONAL = None                                      # the person's own memories (long-term and short-term), made on first use
MEMORY_EXPORT = "memory-export"                        # the folder of the exported memories, in the user data folder
_PAST = None                                          # the index of earlier conversations, made on first use
_DIARY_STORE = None                                   # its encrypted pages
_DIARY = None                                         # the diary (tadamoo/diary.py) with its writer
_MEMORIES = None                                      # the Memories page's side of them
_LESSONS = None                                       # the Lessons page's side
_LEARNED = None                                       # the Learned capabilities page's side
_BENCHMARKS = None                                    # the Benchmarks tab's side, made on first use
GPU_BUSY_UTIL_PCT = 40                                # a GPU this busy while the server is idle belongs to another program
BENCH_GET = ("/api/bench", "/api/bench/preflight", "/api/bench/run", "/api/bench/report", "/api/bench/ranking")
_MEM_WORKER = None                                    # learns from what the person wrote when the GPU is free
_CARDS = None                                         # writes the card of each conversation when it has been quiet, and of the old ones when nothing else works
_EXPORT = export_api.ExportApi()                      # turns a conversation into a file; holds a PDF page for the desktop app's print
_TELEGRAM_PORT = [0]                                  # the port of the server, for the address a chat is given (serve/netaddr.py)
_APPS = None                                          # MCP Apps' side of the page, made on first use
_CONNECTOR_LISTS = {}                                 # what each provider answered, with the time: the lists the Connectors tab shows as available
_CAPS = None                                          # the Settings page's side of capabilities, made on first use
_CAPS_LOCK = threading.Lock()
_IMPORT = None                                        # the import service's side (a test puts its own here), made on first use
_REGISTER = None                                      # the register of open work (a test puts its own here), made on first use
_SKILLS = None                                        # the skill manager's side (a test puts its own here), made on first use
_SKILLS_JOBS = Jobs()                                 # the one installation that runs at a time, whichever request asks
_LLM = None                                           # the Providers page's side of llmswitch, made on first use
_DECISION = None                                      # the decision engines (Models > Decision), made on first use
_STUDIES = None                                       # the studies of TaDaMoo's own limits (serve/self_study.py), made on first use

def _project_store() -> ProjectStore:
    global _PROJECTS
    if _PROJECTS is None:
        _PROJECTS = ProjectStore(userdata.path("journal"))
    return _PROJECTS


def _chat_folder_store() -> ChatFolderStore:
    global _CHAT_FOLDERS
    if _CHAT_FOLDERS is None:
        _CHAT_FOLDERS = ChatFolderStore(userdata.path("chat-folders.json"))
    return _CHAT_FOLDERS


def _task_folders() -> List[Dict[str, str]]:
    """The folders that have a register of open work: the ones the person added, the Chat's own, and the data folder's, for work that runs in a folder nobody added."""
    rows = [{"path": p["path"], "name": p.get("name", "")} for p in _project_store().list()]
    return rows + [{"path": str(userdata.path("chat-workspace")), "name": "Chat"}, {"path": str(userdata.path("journal")), "name": "Other", "optional": True}]


def _board_for(workspace: Any = None) -> TaskBoard:
    """The register of the folder a piece of work runs in; a folder that is not one of the above has none of its own, and its work goes in the data folder's."""
    plans = userdata.path("planner") / "plans"
    folders = _task_folders()
    for f in folders[:-1]:
        if isinstance(workspace, str) and workspace and os.path.normcase(os.path.abspath(workspace)) == os.path.normcase(os.path.abspath(f["path"])):
            return TaskBoard(f["path"], plans)
    return TaskBoard(folders[-1]["path"], plans)


_MODS = None
_MODS_CHECKING = False


def _mods_registry():
    """The mods installed on this PC (the folder `mods` of the user data), made on first use."""
    global _MODS
    if _MODS is None:
        from tadamoo.mods.registry import ModRegistry
        _MODS = ModRegistry(userdata.path("mods"))
    return _MODS


def _plans_service(svc: Service, port: int):
    """The planner's service for this server, made on first use and pointed at the model this server runs."""
    global _PLANS
    if _PLANS is None:
        _PLANS = plans_mod.PlanService(userdata.path("planner"))
    inference_profiles.PLAN_SOURCE = _PLANS.inference_of        # a conversation that carries a plan out reads the plan's settings from it
    from tadamoo.client import TadamooClient
    from tadamoo.llm import client_for
    _PLANS.client_factory = lambda: client_for("planner", TadamooClient(base_url=f"http://127.0.0.1:{port}", api_key=svc.api_key or None))
    if _LLM is not None:
        _PLANS.registry = _LLM.registry
    if _PLAN_HOST is not None and _PLANS.launcher is None:
        handler = _PLAN_HOST.RequestHandlerClass
        bare = handler.__new__(handler)                        # the conversations and the routines are taken from a handler that has no request
        bare.server = _PLAN_HOST
        _PLANS.launcher = bare._launch_plan_run
        _PLANS.run_active = bare._plan_run_active
    return _PLANS


def _start_routines() -> None:
    """With saved routines or plans on disk, the clock of the routines (it also works out the plans' waits) starts now and not at the first
    request, so they run with nobody at the page."""
    try:
        if not (userdata.path("journal") / "routines.json").is_file() and next((userdata.path("planner") / "plans").glob("*.json"), None) is None:
            return
        handler = _PLAN_HOST.RequestHandlerClass
        bare = handler.__new__(handler)                        # the routines are made by a handler that has no request
        bare.server = _PLAN_HOST
        bare._routines()
    except Exception as exc:                                   # the routines never keep the server from starting
        print(f"routines: not started ({type(exc).__name__}: {exc})", file=sys.stderr, flush=True)


PLAN_RUN_SCHEDULE = "at 2099-01-01 00:00"              # the routine that carries a plan on is run by hand, never by this time


def _start_planner(svc: Service, port: int) -> None:
    """With saved planner settings, or plans on disk (or a service already made), the event pump and the sources start now and not at the first request,
    and the plans that were running when the program stopped are taken up again."""
    try:
        folder = userdata.path("planner")
        if _PLANS is None and not (folder / "planner.json").is_file() and next((folder / "plans").glob("*.json"), None) is None:
            return
        service = _plans_service(svc, port)
        service.start()
        service.resume_interrupted()
    except Exception as exc:                                   # the planner never keeps the server from starting
        print(f"planner: not started ({type(exc).__name__}: {exc})", file=sys.stderr, flush=True)


def permission_levels() -> PermissionLevels:
    """The permission level of each channel (tadamoo/permission_level.py), made on first use. A level the voice kept in voice.json is taken once."""
    global _LEVELS
    if _LEVELS is None:
        store = PermissionLevels(userdata.path(permission_level.FILE))
        store.adopt("voice", voice_settings.take_permission())
        _LEVELS = store
    return _LEVELS


def telegram_service(sessions) -> TelegramService:
    """The Telegram bot's service, made on first use; `sessions` gives the conversations it talks to."""
    global _TELEGRAM
    if _TELEGRAM is None:
        _TELEGRAM = TelegramService(tg.Settings(userdata.path("telegram.json")), tg.Token(folder=userdata.user_data_dir()), sessions,
                                    levels=permission_levels(), attachments_dir=userdata.path("attachments"), state_dir=userdata.path("telegram"))
        port = _TELEGRAM_PORT[0]
        _TELEGRAM.network_base = lambda: netaddr.server_base(port) if port else ""
    return _TELEGRAM

from serve.image_ids import owner as image_owner

def _start_telegram(httpd) -> None:
    """With the server: the bot listens when the person turned it on and a token is kept. The conversations are taken from a handler that has no request."""
    handler = httpd.RequestHandlerClass
    bare = handler.__new__(handler)
    bare.server = httpd
    _TELEGRAM_PORT[0] = httpd.server_address[1]
    telegram_service(bare._agent_sessions).start_if_enabled()


def _resume_a2a(httpd) -> None:
    """With the server: the tasks of other programs that it left halfway go on."""
    handler = httpd.RequestHandlerClass
    bare = handler.__new__(handler)
    bare.server = httpd
    try:
        a2a_server.resume(bare._agent_sessions)
    except Exception as exc:                                    # noqa: BLE001 - the server starts anyway
        print(f"[server] warning: a2a: the tasks left halfway could not be taken up: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)


def _diary_store() -> Diary:
    global _DIARY_STORE
    if _DIARY_STORE is None:
        _DIARY_STORE = Diary(userdata.path("personal-memory"), key_dir=userdata.path("vault"))
    return _DIARY_STORE


def stop_sessions() -> None:
    """The server ends: the conversations' processes end with it (the next start finds the conversations again)."""
    a2a_server.shutdown()
    if _TELEGRAM is not None:
        _TELEGRAM.stop()
    netwatch_api.stop()
    canary_api.shutdown()
    billion_context.stop()
    if _ROUTINES is not None:
        _ROUTINES.shutdown()
    if _MEM_WORKER is not None:
        _MEM_WORKER.stop()
    if _DIARY is not None:
        _DIARY.worker.stop()
    if _CARDS is not None:
        _CARDS.stop()
    if _PLANS is not None:
        _PLANS.close()
    if _SESSIONS is not None:
        _SESSIONS.shutdown()
_WALLET = None                                         # the vault and the payment systems, made on first use
_WEBSEARCH = None                                      # Settings > Web search, made on first use
_TELEGRAM = None                                       # the Telegram bot and its settings, made on first use
_LEVELS = None                                         # the permission level of each channel, made on first use
_PERSONAS = None                                       # Settings > Personalities, made on first use
_PERSONA_LEARNING = None                               # a personality learns from a conversation once it is over, when the GPU is free
_IMAGES_AUTOSTARTED = False
_RAG_JOBS = None                                    # the long jobs of the knowledge archives (reading a big document), made on first use
_RAG = None                                            # the knowledge archives (the Knowledge tab), made on first use
_RAG_SYNC = None                                       # the refresh of the archives (their sources, checks and updates), made on first use
_RAG_EMBED = None                                      # the embedding service of the knowledge archives (a worker process on a lease of VRAM), made on first use
_MCP_AUTH = None                                       # the sign-in of the remote MCP servers, made on first use
_MCP_AUTH_LOCK = threading.Lock()
_PLANS = None                                          # the planner's service, made on first use
_PLAN_HOST = None                                      # the running server, from which the planner starts conversations of the agent
from serve.util.reqtrace import RequestTrace
from serve.util.text import IM_END, stop_strings
from serve.api.cache_slot import check_cache_slot


# Anthropic clients add /v1/messages to their base URL themselves, so a base URL that already ends in /v1 makes them
# post /v1/v1/messages. These two paths mean the same as the real ones; nothing else is aliased.
V1_V1_ALIASES = {"/v1/v1/messages": "/v1/messages", "/v1/v1/messages/count_tokens": "/v1/messages/count_tokens"}
BODY_MAX = 256 << 20                        # the most a JSON request body may hold (read into memory)
# The longest a connection may stay silent before its handler thread gives it up: a client whose connection died
# without a close (a laptop sleeping, a link dropping mid-body) would otherwise hold the thread for the life of the
# server. A per-read deadline, not a total one: a slow client that keeps sending is never cut off. A header read that
# expires is ended by handle_one_request itself; a body that stops arriving is the 408 in _read.
HTTP_BODY_S = 60.0
# A static answer (a page, a web file, a font) keeps its connection for the next request, which may come this long later.
KEEP_ALIVE_S = 5.0
# A refusal's drain holds the connection this long for a body that stops arriving.
DRAIN_BODY_S = 2.0
CONTROL_BODY_MAX = 64 << 10                 # the unused body of the control routes
CONTROL_PATHS = ("/api/control/load", "/api/control/unload")   # not part of the interfaces other applications use
HOSTED_TOOLS_NOTED_MAX = 64                 # cap tracked unknown hosted-tool names per service
POST_ONLY_PATHS = frozenset({
    "/v1/chat/completions", "/v1/completions", "/v1/completions/stream", "/v1/messages", "/v1/messages/count_tokens", "/v1/responses",
    "/tokenize", "/detokenize", "/api/v1/generate", "/api/extra/generate/stream", "/api/extra/tokencount",
})
# Routes that change what the server does: a JSON body and no foreign Origin, before any body is read, so another site's page cannot control the model
OWN_PAGE_ROUTES = {
    "/api/monitor/clear": "the request monitor can be cleared",
    "/sleep": "the model can be put to sleep or woken",
    "/wake": "the model can be put to sleep or woken",
    "/pause": "the server can be paused and resumed",
    "/unload": "the model can be loaded or unloaded",
    "/load": "the model can be loaded or unloaded",
    "/v1/load": "the model can be loaded or unloaded",
    "/v1/unload": "the model can be loaded or unloaded",
    "/models/load": "the model can be loaded or unloaded",
    "/models/unload": "the model can be loaded or unloaded",
    "/v1/trace": "a trace dump can be written",
    "/v1/cache/clear": "the conversation cache can be emptied",
}
CLIENT_CONTROL = ("/load", "/unload", "/sleep", "/wake", "/pause", "/v1/load", "/v1/unload", "/models/load", "/models/unload")
CONTROL_HEADER = "X-Tadamoo-Control"
CAPABILITIES = ["answer_now", "logprobs", "documents"]   # listed under /props "basalt"
# the headers a client names its conversation by, then the body's session_id; the engine keeps a conversation in one slot
SESSION_HEADERS = ("x-opencode-session-id", "x-opencode-session", "x-llm-flow-id", "x-claude-code-session-id",
                   "x-session-id", "x-session-affinity", "x-grok-conv-id", "x-grok-session-id")
API_PATHS = ("/v1/chat/completions", "/v1/responses", "/v1/messages")      # the requests the request log records
# the routes of the engine port: the loaded model alone, no agent, no page, no routing to providers
ENGINE_GET = ("/health", "/v1/models", "/models", "/v1/status", "/props", "/slots", "/metrics")
HEALTH_RETRY_AFTER_S = 5                             # the Retry-After of /health's 503 while a model loads (--health-loading 503)
ENGINE_POST = ("/v1/chat/completions", "/v1/completions", "/v1/completions/stream", "/v1/messages", "/v1/messages/count_tokens", "/v1/responses",
               "/v1/answer_now", "/tokenize", "/detokenize", "/apply-template", "/api/v1/generate", "/api/extra/generate/stream", "/api/extra/tokencount")
REQLOG_CHARS_MAX = 64 << 20                 # the most one GET /api/reqlog answer may hold


def json_request(raw: bytes):
    """A request body as JSON; a ValueError (a 400) for JSON the walkers that read a request could not survive."""
    try:
        obj = json.loads(raw)
    except RecursionError:
        raise ValueError("the request body nests too deeply") from None
    if isinstance(obj, (dict, list)) and _json_depth(obj) > JSON_MAX_DEPTH:
        raise ValueError(f"the request body nests more than {JSON_MAX_DEPTH} levels deep")
    return obj


def json_bytes(obj, indent=None) -> bytes:
    # Keep lone surrogates in echoed request fields as JSON escapes and valid text as UTF-8.
    return json.dumps(obj, ensure_ascii=False, indent=indent).encode("utf-8", errors="backslashreplace")


def stream_request(handler):
    """POST /v1/completions/stream's first NDJSON line as the request object, and the generator of the lines
    after it: the session (Service's run_stream) reads them as it runs, so the body is not read whole. BadBody
    for a body that cannot be read; ValueError for a first line that is not a JSON object, or one the walkers
    that read it could not survive."""
    lines = handler._body_lines()
    first = next(lines, None)
    if first is None:
        raise ValueError("the request object is the body's first line")
    try:
        req = json.loads(first)
    except ValueError:
        raise ValueError("the request line is not valid JSON") from None
    except RecursionError:
        raise ValueError("the request line nests too deeply") from None
    if not isinstance(req, dict):
        raise ValueError("send a JSON object")
    if _json_depth(req) > JSON_MAX_DEPTH:
        raise ValueError(f"the request line nests more than {JSON_MAX_DEPTH} levels deep")
    return req, lines


def _chunks_of(lines):
    """The body's lines after the request's as StreamingInputs: blank lines skipped, each one a {"prompt":
    text} or {"prompt_tokens": [ids]} object, with its optional "sampling" overrides and "max_tokens" cap
    (0 or -1: the rest of the context). ValueError for a line that is not one; the pump carries it to the
    session, which ends with it."""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            raise ValueError("an input line is not valid JSON") from None
        except RecursionError:
            raise ValueError("an input line nests too deeply") from None
        if not isinstance(obj, dict):
            raise ValueError("an input line is a JSON object")
        if _json_depth(obj) > JSON_MAX_DEPTH:
            raise ValueError(f"an input line nests more than {JSON_MAX_DEPTH} levels deep")
        has_text, has_ids = "prompt" in obj, "prompt_tokens" in obj
        if has_text == has_ids:
            raise ValueError('an input line carries "prompt" (text) or "prompt_tokens" (ids), exactly one')
        prompt = obj["prompt"] if has_text else obj["prompt_tokens"]
        if has_text:
            if not isinstance(prompt, str):
                raise ValueError("prompt: a string")
        elif not isinstance(prompt, list) or not all(isinstance(t, int) and not isinstance(t, bool) for t in prompt):
            raise ValueError("prompt_tokens: a list of token ids")
        sampling = obj.get("sampling")
        if sampling is not None and not isinstance(sampling, dict):
            raise ValueError("sampling: a JSON object")
        own = dict(sampling) if sampling else None
        if obj.get("max_tokens") is not None:
            own = {**(own or {}), "max_new": _checked_max_tokens(obj, "max_tokens")}
        elif own and own.get("max_new") is not None:
            try:
                _checked_max_tokens(own, "max_new")
            except ValueError:
                raise ValueError("sampling.max_new: expected an integer >= -1") from None
        yield StreamingInput(prompt, own)




def _whole(value) -> int:
    """A whole number from a request, 0 when it is absent; ValueError for anything else."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
        raise ValueError("a whole number")
    return int(value)


def request_path(target: str) -> str:
    """The route of a request target: no query, no trailing slash, and a doubled /v1 of the two Anthropic paths undone."""
    path = target.split("?")[0].rstrip("/")
    return V1_V1_ALIASES.get(path, path)


def _size_text(n: int) -> str:
    return f"{n >> 20} MiB" if n >= 1 << 20 else f"{n >> 10} KiB"


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path))).rstrip(os.sep)


def _same_dir(a: Path, b: Path) -> bool:
    return _norm(a) == _norm(b)


def _inside(path: Path, folder: Path) -> bool:
    """Whether `path` is `folder` or under it, ignoring case on Windows."""
    a, b = _norm(path), _norm(folder)
    return a == b or a.startswith(b + os.sep)


TURN_POLL_S = 0.5                           # how soon a request waiting for its turn notices its client left
MODEL_POST = ("/v1/chat/completions", "/v1/completions", "/v1/completions/stream", "/v1/messages", "/v1/messages/count_tokens", "/v1/responses",
              "/tokenize", "/detokenize", "/apply-template", "/api/v1/generate", "/api/extra/generate/stream", "/api/extra/tokencount")     # the requests that name the model they are for


SHARED_DEFAULTS = {"control_token": "", "remote_admin": False, "allowed_origins": (), "public_name": "", "web": True,
                   "engine_port": 0, "retired_keys": (), "reqlog": RequestLog(enabled=False)}   # what TaDaMoo reads before a model is registered


class ServiceView:
    """The handler's `svc`: the model a request was routed to, else the one the router shows; the settings every model
    shares come from the router's shared settings when they are not a Service of their own."""

    def __init__(self, router: Router):
        object.__setattr__(self, "router", router)
        object.__setattr__(self, "_local", threading.local())

    def bind(self, svc) -> None:
        self._local.svc = svc

    def unbind(self) -> None:
        self._local.svc = None

    def _target(self, name: str):
        r = self.router
        if not isinstance(r.shared, Service) and name in vars(r.shared):
            return r.shared
        bound = getattr(self._local, "svc", None)
        if bound is not None:
            return bound
        return r.shown() if r.services else r.shared

    def __getattr__(self, name):
        target = self._target(name)
        if target is self.router.shared and not isinstance(target, Service) and name in SHARED_DEFAULTS                 and not hasattr(target, name):
            return SHARED_DEFAULTS[name]
        return getattr(target, name)

    def __setattr__(self, name, value):
        setattr(self._target(name), name, value)


def _clean_log_token(text: str, limit: int = 64) -> str:
    """Strip ASCII control characters and bound length before printing an untrusted identifier."""
    clean = re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()
    return clean[:limit] + ("..." if len(clean) > limit else "")


def starting_guard(method):
    """A route that needs a model the server has not registered yet answers 503 with Retry-After."""
    def guarded(self):
        try:
            return method(self)
        except ServerStarting as e:
            self._starting(e)
    return guarded


def as_router(target) -> Router:
    """The router a listener serves: the one given, the one a Service already has, or a new one over that Service."""
    if isinstance(target, Router):
        return target
    if isinstance(target, ServiceView):
        return target.router
    router = vars(target).get("router")
    if router is None:
        router = target.router = Router([target])
        router.client_control = False                   # one model: loading and unloading belong to the page
    return router


class _BodyLimits:
    """What handler_body reads from its shared object: the most a request body may hold, read when it is asked (tests lower BODY_MAX)."""
    max_payload = property(lambda self: BODY_MAX)


_Connection = handler_body.body_reading(_BodyLimits())      # its methods on a connection, borrowed by the handler below


def make_handler(target, remote: bool = False, engine: bool = False):
    """`remote`: the handler of the listener for phones: device keys count only there, and every request needs a key.
    `engine`: the handler of the engine port, which answers only ENGINE_GET and ENGINE_POST, straight from the loaded model."""
    router = as_router(target)
    svc = ServiceView(router)
    live_requests = router.live

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"                       # SSE ends by closing the connection
        timeout = HTTP_BODY_S                               # StreamRequestHandler.setup puts it on the connection
        remote_listener = remote
        engine_listener = engine

        _held_body = None                                  # the body of a request read before it was answered here
        watch_done = None                                   # stops this request's disconnect watcher
        trace = None                                        # this request's entries in the request log
        live = None                                         # this request's entry in the running requests (answer now)
        turn = None                                         # this request's router turn
        sse_open = False                                    # the stream's headers went out

        def _pin_session(self) -> bool:
            """Per-request opt-in (`x-session-conversations: 1`): keep this session pinned to a single slot."""
            return (self.headers.get("x-session-conversations") or "").strip() == "1"

        def log_message(self, fmt, *args):
            pass

        def end_headers(self):
            """A chat response names its request id."""
            if self.live is not None:
                self.send_header("X-Request-Id", self.live.id)
            if getattr(self, "_image_session", None):
                self.send_header("X-Basalt-Image-Session", self._image_session)
            super().end_headers()

        def _pin_session(self) -> bool:
            """Per-request opt-in (`x-session-conversations: 1`): keep this session pinned to a single slot."""
            return (self.headers.get("x-session-conversations") or "").strip() == "1"

        def _request_grammar(self, req) -> dict | None:
            """The request's own `grammar` (GBNF text) or `grammar_schema` (a JSON schema) as the engine's grammar
            request, its `think` left to the caller; None when the request has neither. Every generation API takes
            the two fields, with --gbnf-grammar on."""
            text, schema = req.get("grammar"), req.get("grammar_schema")
            if text is None and schema is None:
                return None
            if not svc.gbnf_grammar:
                raise ValueError("grammar, grammar_schema: start the server with --gbnf-grammar on")
            if text is not None:
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("grammar: a GBNF string")
                if gbnf_group_depth(text) > GBNF_MAX_GROUP_DEPTH:
                    raise ValueError(f"grammar: groups nested more than {GBNF_MAX_GROUP_DEPTH} deep")
                return {"kind": "gbnf", "bnf": text}
            if isinstance(schema, str):
                try:
                    schema = json.loads(schema)
                except (ValueError, RecursionError):    # a string nested deep enough overflows the decoder itself
                    raise ValueError("grammar_schema: a JSON object, or a string holding one") from None
                if _json_depth(schema) > JSON_MAX_DEPTH:
                    raise ValueError(f"grammar_schema nests more than {JSON_MAX_DEPTH} levels deep")
            if not isinstance(schema, dict):
                raise ValueError("grammar_schema: a JSON object, or a string holding one")
            return {"kind": "json_schema", "schema": schema}

        def _explicit_grammar(self, req, own: dict | None, tools=None) -> dict | None:
            """A chat request's grammar for the engine: its own `grammar` / `grammar_schema` when it has one, in
            place of what its response format asks for; else `own`, the grammar its tools and response format
            ask for (Service.grammar_for). A request cannot hold tools and a grammar of its own."""
            explicit = self._request_grammar(req)
            if explicit is None:
                return own
            if tools or (isinstance(own, dict) and own.get("kind") == "tools"):
                raise ValueError("grammar, grammar_schema: a request cannot hold both tools and a grammar")
            return explicit

        def _session_id(self, req) -> str | None:
            """The conversation this request belongs to, or None when it names no session."""
            extra = getattr(svc, "session_headers", ())
            for h in ((*extra, *(h for h in SESSION_HEADERS if h not in extra)) if extra else SESSION_HEADERS):
                v = (self.headers.get(h) or "").strip()
                if v:
                    return v
            v = req.get("session_id") if isinstance(req, dict) else None
            return v if isinstance(v, str) and v else None

        def _open_live(self, rid: str, req: dict, session=None) -> None:
            """Register this request under its response id (and the client's x-client-request-id) for answer now."""
            client = (self.headers.get("x-client-request-id") or "").strip()[:256] or None
            self.live = live_requests.open(rid, self._session_id(req) if session is None else session, client)

        def _session_date_kw(self, kw, req, session, *, pin: bool = True):
            """Template kwargs with the session's pinned date, and the call that pins it once the prompt has rendered."""
            return session_date_kw(router.session_dates, svc.dialect, kw, req, session, pin=pin)

        def _client_gone(self) -> bool:
            """The client hung up: its socket reads as ended (the request is fully read, so data is not a hang-up)."""
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except (OSError, ValueError):
                return True

        def _route_model(self, path: str, req: dict) -> bool:
            """Bind `svc` to the model the request names; False after the 404 for a name that serves nothing."""
            requested = req.get("model")
            raw_model_optional = requested is None and path in ("/tokenize", "/detokenize", "/apply-template", "/v1/completions", "/v1/completions/stream", "/api/v1/generate", "/api/extra/generate/stream", "/api/extra/tokencount")
            router.await_model(requested)                # a model still being registered is waited for, bounded
            target = router.shown() if raw_model_optional else router.service_for(requested)
            if target is None and router.one_name and isinstance(requested, str) and (
                    requested.strip() or getattr(router.shown(), "model_catalog", None) is not None):
                target = router.shown()                  # one model: a name that routes nowhere else is still served by it;
                                                         # with the folders' catalog (TaDaMoo) an empty name too
            if target is None:
                self._unknown_model(path, requested)
                return False
            svc.bind(target)
            return True

        def _take_turn(self, stream: bool = False, *, messages=None, prompt: str = "", forced: bool = False) -> None:
            """Wait for this request's model to be loaded and its turn to come, which may take a swap. A stream gets
            its headers and keep-alives while it waits; a client that leaves gives its place up (ClientGone)."""
            if self.turn is not None:
                return
            live = self.live
            model = getattr(svc._local, "svc", None) or router.shown()
            prefix = ""
            if live is not None and not live.session and base_of(model) in router.pools:
                if messages is None:
                    prefix = "text\n" + prompt[:POOL_PREFIX_CHARS]
                else:
                    chunks = ["chat\n"]               # each message its own boundary, so added turns keep the earlier prefix
                    remaining = POOL_PREFIX_CHARS - len(chunks[0])
                    for message in messages:
                        chunk = json.dumps(message, sort_keys=True, ensure_ascii=False)[:remaining] + "\n"
                        chunks.append(chunk)
                        remaining -= len(chunk)
                        if remaining <= 0:
                            break
                    prefix = "".join(chunks)
            self.turn = router.join(model, generation=True, session=live.session if live else None, prefix=prefix,
                                    forced=forced)
            if not router.wait(self.turn, 0):
                beat = time.monotonic()
                while not router.wait(self.turn, router.poll_s(self.turn, TURN_POLL_S)):
                    if self._client_gone():
                        raise ClientGone
                    router.check_timeout(self.turn)
                    if stream and time.monotonic() - beat >= QUEUE_BEAT_S:
                        beat = time.monotonic()
                        try:
                            self._sse()
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
                        except OSError:
                            raise ClientGone from None
            svc.bind(on_replica(model, self.turn.replica))

        def _metrics(self) -> None:
            """GET /metrics: the shown model's (or ?model=NAME's) numbers as JSON, or every model's in Prometheus text
            (Accept: text/plain or ?format=prometheus)."""
            from serve.prometheus import CONTENT_TYPE as PROM_CT, prom_entries, render_prometheus, wants_prometheus
            qs = parse_qs(urlsplit(self.path).query)
            name = qs.get("model", [None])[0]
            if wants_prometheus(self.headers.get("Accept"), qs.get("format", [None])[0]):
                svcs = [router.service_for(name)] if name is not None else (list(router.services) or [router.shown()])
                if None in svcs:
                    return self._json(404, {"error": {"message": "model not found"}})
                body = render_prometheus(prom_entries(router, svcs)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", PROM_CT)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            shown = router.shown() if name is None else router.service_for(name)
            if shown is None:
                return self._json(404, {"error": {"message": "model not found"}})
            self._json(200, router.metrics(shown))

        def _one_model(self, name: str) -> None:
            """OpenAI's model retrieve (GET /v1/models/{id}): the row the list has for this id, else OpenAI's 404."""
            name = unquote(name).strip("/")
            row = next((m for m in router.models() if m.get("id") == name), None)
            if row is None:
                return self._json(404, {"error": {"type": "invalid_request_error", "param": None,
                                                  "message": f"The model '{name}' does not exist",
                                                  "code": "model_not_found"}})
            self._json(200, row)

        def _unknown_model(self, path, name):
            """404 for a name that serves nothing, or no name where several models are configured, in the shape of the
            API called."""
            anthropic = path.startswith("/v1/messages")
            if name is None:
                text = "model: required" if anthropic else "model is required"
            else:
                text = f"model: {name}" if anthropic else f"The model '{name}' does not exist"
            if anthropic:
                self._json(404, {"type": "error", "error": {"type": "not_found_error", "message": text}})
            else:
                self._json(404, responses_error_body(text, "invalid_request_error", "model", "model_not_found"))

        def _died(self, e) -> str:
            return str(e) if router.stopping else f"{e}; the next request restarts it"

        def _queue_refused(self, e) -> None:
            """A queue limit's answer, in the shape of the API called: 429 for a full queue, 503 for a wait that ran out; a stream that already
            sent its keep-alives gets it as its error event."""
            full = isinstance(e, QueueFull)
            if request_path(self.path) == "/v1/messages":
                body = {"type": "error", "error": {"type": "rate_limit_error" if full else "overloaded_error", "message": str(e)}}
            else:
                body = responses_error_body(str(e), "rate_limit_error" if full else "server_error", code="rate_limit_exceeded" if full else "queue_timeout")
            self._json(429 if full else 503, body, {"Retry-After": str(RETRY_AFTER_S)})

        def _starting(self, e) -> None:
            self._json(503, {"error": {"type": "server_error", "message": str(e)}}, {"Retry-After": str(RETRY_AFTER_S)})

        def _end_turn(self) -> None:
            if self.turn is not None:
                router.leave(self.turn)
                self.turn = None
            svc.unbind()

        def setup(self):
            """The request's reads carry the head's total deadline until its headers are in (parse_request)."""
            super().setup()
            self._sock_read_lock = threading.Lock()
            self.rfile = io.BufferedReader(handler_body._Deadline(self.rfile.detach(), self.connection,
                                                                  time.monotonic() + handler_body.HTTP_HEAD_S))

        def _new_request(self) -> None:
            """A connection's next request starts as a first one: HTTP/1.0 that closes, unless a static answer keeps
            it open; the handler's own timeout per read (the class attribute, 60 s by default); no image session
            of the last request. Its request line is read before this runs, under the deadline that _static set
            (or setup's, for a first request)."""
            self.protocol_version = "HTTP/1.0"
            self.close_connection = True
            self.connection.settimeout(self.timeout)
            self._image_session = None

        def _static(self, asset, ctype: str, cache: str, headers=None) -> None:
            """A file or page of the console: 304 when the client has this version, else the body, gzip when the
            client takes it. Its connection stays open for the next request when the request was HTTP/1.1 with
            no body and no Connection: close; its next request line gets KEEP_ALIVE_S of idle time, and HTTP_HEAD_S
            in all."""
            gz = asset.gz is not None and web_files.accepts_gzip(self.headers.get("Accept-Encoding", ""))
            etag = f'"{asset.hash}-gz"' if gz else f'"{asset.hash}"'
            wants = [t.strip().lower() for t in (self.headers.get("Connection") or "").split(",")]
            # header text the parser left over (a stray CR, a colon-less line) may hold a length it did not read
            keep = (self.request_version == "HTTP/1.1" and "close" not in wants and not self.headers.defects
                    and not self.headers.get_payload()
                    and self.headers.get("Content-Length") is None and self.headers.get("Transfer-Encoding") is None)
            if keep:
                self.protocol_version = "HTTP/1.1"
            body = asset.gz if gz else asset.body
            not_mod = web_files.not_modified(self.headers.get("If-None-Match"), etag)
            self.send_response(304 if not_mod else 200)
            if not not_mod:                             # a 304 has no body, and no length or type of its own (RFC 9110)
                self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache)
            self.send_header("ETag", etag)
            self.send_header("Vary", "Accept-Encoding")
            if gz and not not_mod:
                self.send_header("Content-Encoding", "gzip")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            if not not_mod:
                self.send_header("Content-Length", str(len(body)))
            if keep:
                self.send_header("Connection", "keep-alive")
                self.send_header("Keep-Alive", f"timeout={KEEP_ALIVE_S - 1:g}")  # a second under the real idle wait
            self.end_headers()
            if not not_mod:
                self.wfile.write(body)
            self.close_connection = not keep
            if keep:
                self.connection.settimeout(KEEP_ALIVE_S)
                self.rfile.raw.deadline = time.monotonic() + HTTP_HEAD_S

        def parse_request(self) -> bool:
            """Every request, whatever its method and also a WebSocket upgrade, passes the origin guard (serve/origin_guard.py) first."""
            self._new_request()                                 # one connection carries several requests
            try:
                parsed = super().parse_request()
            finally:
                self.rfile.raw.deadline = None
            if not parsed:
                return False
            refused = origin_guard.refusal(self.command, self.path, self.headers, host_rule=not (self.remote_listener or svc.api_key),
                                           proven=self._proven(), allowed=getattr(svc, "allowed_hosts", ()), own_name=socket.gethostname(),
                                           allowed_origins=(*getattr(svc, "allowed_origins", ()), *getattr(svc, "trusted_origins", ())))
            if refused is None:
                self._remote_admin()
                return True
            print(f"[server] refused {self.command} {self.path.split('?', 1)[0][:200]}: {refused.code}", file=sys.stderr, flush=True)
            self._discard_body()
            self.close_connection = True
            if voice_compat.owns(self.path.split("?")[0].rstrip("/")):                    # callAPIcall's routes answer in their own shape
                self._json(403, {"error": refused.message, "code": "forbidden", "reason": refused.code})
            else:
                self._json(403, {"error": {"type": "forbidden", "code": refused.code, "message": refused.message}})
            return False

        def _remote_admin(self) -> None:
            """--remote-admin: a request from another machine that carries the server key is handled as one from this PC, so the page and the app can change what only this PC
            could. It needs the key (a server with none never does this) and is for the main listener: the phones' listener keeps its own rules."""
            if not getattr(svc, "remote_admin", False) or self.remote_listener or settings.is_loopback(self.client_address[0]):
                return
            auth = self.headers.get("Authorization", "")
            given = auth[7:].strip() if auth.lower().startswith("bearer ") else self.headers.get("x-api-key", "")
            if given and svc.api_key and key_matches(given, svc.api_key):
                self.client_address = ("127.0.0.1", self.client_address[1])

        def _retired_key(self, given: str) -> bool:
            """A key that was replaced from a client is still believed from this machine (the conversations already running hold it) until the server is started again."""
            return bool(getattr(svc, "retired_keys", None)) and settings.is_loopback(self.client_address[0]) and not self.remote_listener \
                and any(key_matches(given, k) for k in svc.retired_keys)

        def _proven(self) -> bool:
            """The request carries the API key or the control secret in a header, which a page of another site cannot send."""
            auth = self.headers.get("Authorization", "")
            given = auth[7:].strip() if auth.lower().startswith("bearer ") else self.headers.get("x-api-key", "")
            if svc.api_key and given and key_matches(given, svc.api_key):
                return True
            if given and self._retired_key(given):
                return True
            control = self.headers.get(CONTROL_HEADER, "")
            return bool(svc.control_token and control and key_matches(control, svc.control_token))

        _chunked, _read, _readline, _read_chunked, _body, _body_lines = (_Connection._chunked, _Connection._read, _Connection._readline,
                                                                         _Connection._read_chunked, _Connection._body, _Connection._body_lines)

        # the watcher of a client that hangs up, the reader of a body that arrives while the answer goes out, and the orderly close of
        # the connection (serve/handler_body.py)
        _feed_state = _watch_thread = _sock_read_lock = cancel = None
        _client_cancel = _Connection._client_cancel
        _read_lock, _watch_client = _Connection._read_lock, _Connection._watch_client
        _start_body_feed, _stop_body_feed, finish = _Connection._start_body_feed, _Connection._stop_body_feed, _Connection.finish

        def _cors(self):
            """CORS headers for /v1/*, never for the server's own controls. With no `cors_origins` set (the default) any web page may use it; with a list only those
            origins ("*": every one)."""
            if not self.path.split("?")[0].startswith("/v1/"):
                return
            allowed = getattr(svc, "cors_origins", None)
            if not allowed or "*" in allowed:
                self.send_header("Access-Control-Allow-Origin", "*")
            else:
                origin = (self.headers.get("Origin") or "").strip().rstrip("/")
                if origin not in allowed:
                    return
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            # echo the requested headers: "*" does not cover Authorization
            asked = self.headers.get("Access-Control-Request-Headers")
            self.send_header("Access-Control-Allow-Headers",
                             asked or "Authorization, Content-Type, x-api-key, anthropic-version, anthropic-beta")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Access-Control-Expose-Headers", "X-Request-Id, X-Basalt-Image-Session")

        def do_OPTIONS(self):
            # preflights carry no credentials, so no API key check
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _stream_error(self, obj) -> None:
            """An error after the stream's headers went out (a request that waited for a swap), in the API's own form."""
            path = request_path(self.path)
            err = obj.get("error") if isinstance(obj.get("error"), dict) else {"message": str(obj)}
            if path == "/v1/messages":
                data = b"event: error\ndata: " + json_bytes({"type": "error", "error": err}) + b"\n\n"
            elif path == "/v1/responses":
                data = b"event: error\ndata: " + json_bytes({"type": "error", "code": err.get("code"), "message": err.get("message")}) + b"\n\n"
            else:
                data = b"data: " + json_bytes({"error": err}) + b"\n\ndata: [DONE]\n\n"
            self.wfile.write(data)
            self.wfile.flush()

        def _json(self, code, obj, headers=None):
            if getattr(svc._local, "svc", None) is not None:
                svc.monitor.json(code, obj)
            if self.sse_open:
                return self._stream_error(obj)
            body = json_bytes(obj)
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if self.trace is not None and code >= 400:
                self.trace.error_body(code, obj)

        _key_row = None                                      # the device key a phone came with
        _via_key = False                                     # a phone proved itself with a key
        _via_voice = False                                   # the voice service proved itself with its token (voice_service.accepts_token)

        def _outside(self) -> bool:
            """A request that came through the listener for phones."""
            return self.remote_listener

        def _address(self) -> str:
            """The address this client reaches the server at, or "" when it is at this machine (serve/netaddr.py)."""
            return netaddr.client_base(self.client_address[0], self.headers.get("Host", ""), self.server.server_address[1], netaddr.forwarded(self.headers, self.client_address[0]))

        def _reader(self) -> str:
            """Where the person reads the answers: a paired phone, a browser on another device, or this PC."""
            if self._key_row:
                return "phone"
            return "this PC" if settings.is_loopback(self.client_address[0]) else "another device"

        def _local_or_device(self) -> bool:
            """This PC, or a phone that came through the listener for phones with one of the keys."""
            if not self.remote_listener:
                return settings.is_loopback(self.client_address[0])
            remote = getattr(svc, "remote", None)
            return self._via_key and remote is not None and remote.listening

        def _page_file(self) -> bool:
            """A GET of the page or one of its own files (the code the page is made of): the one request a web view cannot send a header with."""
            path = request_path(self.path)
            return self.command == "GET" and (path == "" or path.startswith(("/web/", "/fonts/")))

        def _cookie_key(self) -> str:
            """The key a web view carries in its cookie (`tadamoo_key`), read only for the page and its files, never for an API call."""
            if not self._page_file():
                return ""
            try:
                jar = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return ""
            return unquote(jar["tadamoo_key"].value) if "tadamoo_key" in jar else ""

        def _authorized(self) -> bool:
            auth = self.headers.get("Authorization", "")
            given = auth[7:].strip() if auth.lower().startswith("bearer ") else self.headers.get("x-api-key", "")
            given = given or self._cookie_key()
            if given and not self.remote_listener and voice_service.accepts_token(given, self.command, self.path, self.client_address[0]):
                self._via_voice = True
                return True
            if svc.api_key and key_matches(given, svc.api_key):
                self._via_key = self.remote_listener
                return True
            if svc.api_key and given and self._retired_key(given):
                return True
            keys = getattr(svc, "keys", None)
            row = keys.verify(given) if self.remote_listener and keys is not None and given else None
            if row is not None:
                self._key_row, self._via_key = row, True
                return True
            if not svc.api_key and not self.remote_listener:      # no key set: the server's own page works as before
                return True
            gone = keys.expired_label(given) if self.remote_listener and keys is not None and given else None
            self._discard_body()                                  # the answer reaches a client that is still sending
            if gone is not None:
                self._json(401, {"error": {"type": "authentication_error", "code": "key_expired",
                                           "message": f"the key of '{gone}' has expired: renew it in Settings > Phones on the PC"}})
                return False
            self._json(401, {"error": {"type": "authentication_error", "message": "missing or wrong API key"}})
            return False

        def _phone_mode_ok(self, mode) -> bool:
            if mode in MODE_ORDER:
                return True
            self._json(400, {"error": {"type": "invalid_request_error", "message": "the mode is one of: " + ", ".join(MODE_ORDER)}})
            return False

        def _phone_limits(self, mode=None, rules=None, req=None) -> bool:
            """A conversation started or switched from a phone gets the modes and the rules the person fixed on the PC: a mode above the limit
            or rules of the phone's own are refused (the reply says where to change the limit), and the PC's rules take the place of the phone's."""
            if not self.remote_listener:
                return True
            remote = svc.remote
            if remote.phone_chooses:                                          # the person let phones choose: what the phone asks for stands
                return mode is None or self._phone_mode_ok(mode)
            if mode is not None and not remote.mode_allowed(mode):
                self._json(403, {"error": {"type": "forbidden", "code": "phone_mode_limit",
                                           "message": f"a phone can use the modes up to '{remote.max_mode}'; the limit is set in Settings > Phones on the PC"}})
                return False
            if rules:
                self._json(403, {"error": {"type": "forbidden", "code": "phone_rules",
                                           "message": "a phone cannot set permission rules; the rules for phones are set in Settings > Phones on the PC"}})
                return False
            if req is not None:
                req["allow"] = list(remote.rules)
            return True

        def _not_engine_route(self) -> bool:
            """On the engine port, a route that is not the model's: answered 404 here (True)."""
            if not self.engine_listener:
                return False
            path = request_path(self.path)
            allowed = ENGINE_POST if self.command == "POST" else ENGINE_GET if self.command == "GET" else ()
            if path in allowed or (path.startswith("/v1/responses/") and self.command in ("GET", "POST")):
                return False
            self._discard_body()
            self._json(404, {"error": {"message": "not found: this port serves the loaded model alone (/v1)"}})
            return True

        def _compat(self) -> bool:
            """callAPIcall's routes (serve/voice_compat.py): True when the request was theirs and has been answered."""
            if self._not_engine_route():
                return True
            if not voice_compat.owns(self.path.split("?")[0].rstrip("/")):
                return False
            voice_compat.handle(self, svc)
            return True

        def do_PUT(self):
            if not self._compat():
                self._discard_body()
                self._json(404, {"error": {"message": "not found"}})

        do_PATCH = do_PUT

        def do_DELETE(self):
            if a2a_server.owns(request_path(self.path)):
                return a2a_server.handle(self, "DELETE", request_path(self.path), self._agent_sessions, self._body)
            self.do_PUT()

        @starting_guard
        def do_GET(self):
            if a2a_server.owns(request_path(self.path)):               # another program's agent task: its own key, not the server's
                return a2a_server.handle(self, "GET", request_path(self.path), self._agent_sessions, self._body)
            if self._compat():
                return
            path = request_path(self.path)
            if path == "/api/outbox/count":                              # the polling hook: only the number of unconfirmed messages, no key needed
                return outbox_api.count_get(self)
            if self.remote_listener and not self._authorized():          # every request to the listener for phones needs a key
                return
            if path == "/api/outbox":
                return outbox_api.get(self)
            if path == "/api/outbox/box":
                return self._outbox_box(lambda: outbox_api.box(parse_qs(urlsplit(self.path).query)))
            if not getattr(svc, "web", True) and (path == "" or path.startswith(("/web/", "/fonts/"))):
                return self._no_web(path)                              # --no-web: the API only
            if path.startswith("/fonts/"):
                name = path[len("/fonts/"):]
                asset = web_files.load(web_files.WEB / "fonts" / name) if "/" not in name and "\\" not in name and name.endswith(".woff2") else None
                if asset is None:
                    self._json(404, {"error": {"message": "not found"}})
                    return
                return self._static(asset, "font/woff2", "max-age=86400")
            if path.startswith("/gui-editor/") and gui_editor.here():      # the owner's editor of the interface: only in a source tree that has it
                return gui_editor.send_file(self, path[len("/gui-editor/"):])
            if path.startswith("/web/"):
                name = path[len("/web/"):]
                types = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                         ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".html": "text/html; charset=utf-8"}
                f = web_files.WEB / name
                ext = os.path.splitext(name)[1]
                vendored = name.startswith("vendor/") and name.count("/") == 1 and "\\" not in name and not name.endswith(".txt")      # one folder of third-party scripts
                manual = re.fullmatch(r"help/(img/)?[A-Za-z0-9_-]+\.(html|webp|css|js)", name) is not None                            # the user manual and its pictures
                if ext == ".html" and not manual:
                    ext = ""
                asset = None if (("/" in name or "\\" in name) and not vendored and not manual) or ext not in types else web_files.load(f)
                if asset is None:
                    self._json(404, {"error": {"message": "not found"}})
                    return
                v = parse_qs(urlsplit(self.path).query).get("v", [""])[0]
                cache = "max-age=31536000, immutable" if v and v == asset.hash else "no-cache"
                return self._static(asset, types[ext], cache)
            if path.startswith("/api/export/held/"):
                self._export_held(path[len("/api/export/held/"):])
                return
            if path == "/openapi.json":                          # the API's own document; inert without a client, like the page
                build = router.build()
                return self._json(200, openapi_spec(build["version"] if build else None))
            if path in ("/docs", "/redoc"):
                body = docs_page(path).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/metrics":
                if self._authorized():
                    self._metrics()
            elif path == "/api/vram/history":
                if self._authorized():
                    span = parse_qs(urlsplit(self.path).query).get("range", ["300"])[0]
                    hist = getattr(getattr(svc, "telemetry", None), "vram_history", None)
                    self._json(200, hist(int(span) if span.isdigit() else 300) if hist else {"gpus": []})
            elif path == "/api/vram/explorer":
                if self._authorized():
                    gpu = parse_qs(urlsplit(self.path).query).get("gpu", ["0"])[0]
                    explorer = svc.vram_explorer()
                    explorer.start()
                    self._json(200, explorer.snapshot(int(gpu) if gpu.isdigit() else 0))
            elif path == "/api/vram/processes":
                if self._authorized():
                    query = parse_qs(urlsplit(self.path).query)
                    gpu, span = query.get("gpu", ["0"])[0], query.get("range", ["300"])[0]
                    explorer = svc.vram_explorer()
                    explorer.start()
                    self._json(200, explorer.processes(int(gpu) if gpu.isdigit() else 0, int(span) if span.isdigit() else 300))
            elif path == "/api/logs":
                if self._authorized():
                    self._logs()
            elif path == "/api/reqlog":
                if self._authorized():
                    self._reqlog()
            elif path == "/api/reqlog/export":
                if self._authorized():
                    self._reqlog_export()
            elif path == "/api/settings":
                if self._authorized():
                    self._settings_get()
            elif path == "/api/control-secret":
                if self._authorized():
                    self._control_secret_get()
            elif path == "/api/loader":
                if self._authorized():
                    self._json(200, loader_api.info(svc))
            elif path.startswith("/api/loader/engines/") and path.endswith("/models"):
                if self._authorized():
                    eid = path.split("/")[4]
                    self._json(200 if eid in engines.ENGINES else 404,
                               {"models": engine_host.models(eid), "profiles": profiles.engine_profiles(eid)})
            elif path == "/api/loader/engines":
                if self._authorized():
                    every = parse_qs(urlsplit(self.path).query).get("all", ["0"])[0] in ("1", "true")
                    self._json(200, loader_api.engines_info(every))
            elif path in ("/api/setup", "/api/setup/models", "/api/setup/queue"):
                if self._authorized():
                    self._setup_get(path)
            elif path == "/api/wizard":
                if self._authorized():
                    model = parse_qs(urlsplit(self.path).query).get("model", [None])[0]
                    try:
                        self._json(200, loader_api.wizard_info(svc, model or None))
                    except ValueError as e:
                        self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            elif path == "/api/profiles":
                if self._authorized():
                    # the summaries are for ?model= (the Loader's chosen .basalt), else the running model
                    model = parse_qs(urlsplit(self.path).query).get("model", [None])[0]
                    try:
                        facts = loader_api.facts_of(svc, model or None)
                    except ValueError:
                        facts = loader_api.sup_of(svc).facts
                    # planned as the Loader plans a load: the running engine's memory is given back first
                    holds, holds_vram = loader_api.engine_holds(svc)
                    self._json(200, profiles.listing(loader.system_now(getattr(svc, "gpu_index", 0)), facts,
                                                     holds, holds_vram))
            elif path == "/api/profiles/export":
                if self._authorized():
                    body = json_bytes(profiles.export(), indent=2)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Disposition", 'attachment; filename="basalt-profiles.json"')
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            elif path == "/api/models":
                if self._authorized():
                    rescan = parse_qs(urlsplit(self.path).query).get("rescan", ["0"])[0] in ("1", "true")
                    self._json(200, self._models_listing(rescan))
            elif path == "/api/models/job":
                if self._authorized():
                    self._json(200, models.JOBS.status())
            elif path == "/api/bench/overview":
                if self._authorized():
                    self._json(200, self._bench_overview())
            elif path == "/api/bench/job":
                if self._authorized():
                    self._json(200, benchrun.JOBS.status())
            elif path == "/api/models/catalog":
                if self._authorized():
                    self._json(200, self._catalog())
            elif path == "/api/models/download":
                if self._authorized():
                    self._json(200, downloads.DOWNLOADS.status())
            elif path == "/api/models/hf":
                if self._authorized():
                    self._hf_status()
            elif path == "/api/loader/status":
                if self._authorized():
                    self._json(200, {**loader_api.sup_of(svc).status(), "loaded": svc.loaded(), "loading": svc.loading,
                                     "standby": bool(getattr(svc, "standby", False)), "engine_installed": bool(getattr(svc, "engine_installed", True)),
                                     "max_context": svc.engine.max_context, "hosted": engine_host.HOST.facts()})      # another engine that serves in place of Basalt-Plus
            elif path == "/api/tasks":
                if self._authorized():
                    self._json(200, self._tasks_view())
            elif path == "/api/changes":
                if self._authorized():
                    self._json(200, _CHANGES.view())
            elif path.startswith("/api/files/"):
                if self._authorized():
                    self._fs_get(path)
            elif path == "/api/remote/hello":
                if self._authorized():
                    self._json(200, {"name": "TaDaMoo", "ok": True, "device": (self._key_row or {}).get("label", ""), "loaded": bool(svc.loaded())})
            elif path == "/api/remote/peers":
                if self._authorized():
                    self._json(200, {"peers": tailscale_peers()})
            elif path == "/api/remote":
                if self._authorized():
                    self._remote_get()
            elif path == "/api/agent/commands":
                if self._authorized():
                    self._json(200, self._cli_commands().listing((parse_qs(urlsplit(self.path).query).get("lang") or ["it"])[0]))
            elif path.startswith("/api/agent/"):
                if self._authorized():
                    self._agent_get(path)
            elif path in ("/api/routines", "/api/routines/runs"):
                if self._authorized():
                    self._routines_get(path)
            elif path == "/api/file-owners":
                if self._authorized():
                    self._file_owners_get(path)
            elif path == "/api/sessions-base":
                if self._authorized():
                    self._sessions_base_get()
            elif path == "/api/server-key":
                if self._authorized():
                    self._json(200, server_key.view(svc, self._key_store()))
            elif path == "/api/admin/engine":
                self._admin_engine(False)
            elif path == "/api/computer":
                if self._authorized():
                    self._json(200, computer_api.view(ComputerPrefs(userdata.path("computer.json"))))
            elif path == "/api/network/ping":                  # what the network test asks: no key, and it says what arrived
                self._json(200, network_api.ping_body(self.headers, self.client_address[0]))
            elif path == "/api/network":
                if self._authorized():
                    self._json(200, network_api.view(svc, self.server.server_address[:2], settings.is_loopback(self.client_address[0])))
            elif path == "/api/a2a":
                if self._authorized():
                    self._json(200, a2a_api.view(self.headers.get("Host", ""), str(self.client_address[0])))
            elif path == "/api/monitor":
                if self._authorized():
                    rid = (parse_qs(urlsplit(self.path).query).get("id") or [None])[0]
                    data = monitor.gather(router.services, rid)
                    if rid is not None and data is None:
                        self._json(404, {"error": {"message": "request not found"}})
                    else:
                        self._json(200, data)
            elif path == "/api/attention":
                if self._authorized():
                    self._json(200, {"cron": _ROUTINES.attention() if _ROUTINES is not None else {"t": 0.0},
                                     "plans": _PLANS.attention() if _PLANS is not None else {"t": 0.0},
                                     "rag": rag_attention(self._rag_store()),
                                     "actions": {"count": self._actions().count()}})
            elif path == "/api/smarthome":
                if self._authorized():
                    self._json(200, smarthome_api.overview(userdata.user_data_dir()))
            elif path == "/api/smarthome/discover":
                if self._authorized():
                    self._json(200, smarthome_api.discover(userdata.user_data_dir()))
            elif path.startswith("/api/alerts/"):
                if self._authorized():
                    row = self._alert_board().get(unquote(path[len("/api/alerts/"):]))
                    self._json(200, row) if row else self._json(404, {"error": {"message": "no such alert"}})
            elif path == "/api/health":                 # what the watch-health plugin has been sent (serve/health_store.py)
                if self._authorized():
                    self._json(200, health_store.overview(userdata.user_data_dir()))
            elif path == "/api/actions":
                if self._authorized():
                    channel = (parse_qs(urlsplit(self.path).query).get("channel") or [""])[0]
                    self._json(200, self._actions().view(channel))
            elif path == "/api/technical-session":
                if self._authorized():
                    self._json(200, {"on": side_uses.session_on()})
            elif path == "/api/persistence":
                if self._authorized():
                    self._json(200, {"on": persistence.Prefs(userdata.path(persistence.FILE)).read()})
            elif path == "/api/next-steps":
                if self._authorized():
                    self._json(200, {"on": nextsteps.prefs(userdata.path(nextsteps.FILE)).read()})
            elif path == "/api/self-limits":
                if self._authorized():
                    self._json(200, {"on": selflimits.prefs(userdata.path(selflimits.DIR)).read(), "limits": self._studies().rows(), "copy": self._studies().copy_ready(),
                                     "sync": self._studies().sync_state()})
            elif path == "/api/self-limits/proposal":
                if self._authorized():
                    try:
                        self._json(200, self._studies().proposal((parse_qs(urlsplit(self.path).query).get("key") or [""])[0]))
                    except KeyError:
                        self._json(404, {"error": {"type": "self-limits", "message": "no proposal for that limit"}})
            elif path == "/api/inference/profiles" or path.startswith("/api/inference/component/"):
                if self._authorized():
                    self._inference(path)
            elif path == "/api/mods" or path.startswith("/api/mods/"):
                if self._authorized():
                    self._mods(path)
            elif path == "/api/personal-skills" or path.startswith("/api/personal-skills/"):
                if self._authorized():
                    self._pskills_get(path)
            elif path == "/api/import" or path.startswith("/api/import/"):
                if self._authorized():
                    self._import(path, False)
            elif path == "/api/skills" or path.startswith("/api/skills/"):
                if self._authorized():
                    self._skills(path, False)
            elif path == "/api/register" or path == "/api/register/history":
                if self._authorized():
                    self._register(path, False)
            elif path == "/api/mcp-apps/config" or path.startswith("/api/mcp-apps/template/"):
                if self._authorized():
                    self._mcp_apps_get(path)
            elif path in ("/api/capabilities", "/api/capabilities/review", "/api/capabilities/online", "/api/capabilities/requests"):
                if self._authorized():
                    self._capabilities_get(path)
            elif path in ("/api/darkweb", "/api/darkweb/leaks", "/api/darkweb/custom"):
                if self._authorized():
                    self._darkweb(path)
            elif path in ("/api/connectors", "/api/connectors/item", "/api/connectors/providers", "/api/connectors/settings", "/api/connectors/config", "/api/connectors/nvidia",
                          "/api/connectors/accounts", "/api/connectors/github-token"):
                if self._authorized():
                    self._connectors_get(path)
            elif path == "/api/contacts":
                if self._authorized():
                    self._json(200, self._contacts_api().view())
            elif path == "/api/netwatch" or path.startswith("/api/netwatch/"):
                if self._authorized():
                    self._netwatch(path, None)
            elif path == "/api/installs":
                if self._authorized():
                    self._installs(path, False)
            elif path == "/api/components":
                if self._authorized():
                    self._components(path, False)
            elif path == "/api/rea":
                if self._authorized():
                    self._rea(path, False)
            elif path == "/api/llamacpp":
                if self._authorized():
                    self._llamacpp(path, False)
            elif path == "/api/canary" or path.startswith("/api/canary/"):
                if self._authorized():
                    self._canary(path, None)
            elif path == "/canary" or path.startswith("/canary/"):
                self._canary_gui("GET")
            elif path == "/api/billion-context":
                if self._authorized():
                    self._json(200, billion_context.get().view())
            elif path == "/api/side-uses":
                if self._authorized():
                    self._json(200, self._side_uses_view())
            elif path == "/api/language-check":
                if self._authorized():
                    self._json(200, self._language_check_view())
            elif path == "/api/knowledge":
                if self._authorized():
                    self._json(200, KnowledgePrefs(userdata.path("knowledge.json")).view())
            elif path == "/api/intake":
                if self._authorized():
                    self._json(200, IntakePrefs(userdata.path("intake.json")).view())
            elif path == "/api/gate":
                if self._authorized():
                    self._json(200, GatePrefs(userdata.path("gate.json")).view())
            elif path == "/api/terminal":
                if self._authorized():
                    self._json(200, TerminalPrefs(userdata.path("terminal.json")).view())
            elif path == "/api/usage":
                if self._authorized():
                    query = parse_qs(urlsplit(self.path).query)

                    def when(name: str):
                        try:
                            return float((query.get(name) or [""])[0])
                        except ValueError:
                            return None
                    start, end = when("from"), when("to")
                    self._json(200, UsageLog().report(start if start is not None and start > 0 else 0.0, end))
            elif path == "/api/coding":
                if self._authorized():
                    self._coding_get()
            elif path == "/api/memories":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the memories are shown only on the PC the server runs on"}})
                    q = parse_qs(urlsplit(self.path).query)
                    self._json(200, self._memories().overview((q.get("q") or [""])[0][:200], (q.get("kind") or [""])[0], (q.get("section") or [""])[0]))
            elif path == "/api/diary":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the diary is shown only on the PC the server runs on"}})
                    q = parse_qs(urlsplit(self.path).query)
                    try:
                        self._json(200, self._diary().overview((q.get("before") or [""])[0], (q.get("q") or [""])[0][:200]))
                    except DiaryError as e:
                        self._json(400, {"error": {"type": "diary", "message": str(e)}})
            elif path in BENCH_GET:
                if self._authorized():
                    self._benchmarks_get(path)
            elif path == "/api/learned":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the learned capabilities are shown only on the PC the server runs on"}})
                    self._json(200, self._learned().overview())
            elif path == "/api/lessons":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the lessons are shown only on the PC the server runs on"}})
                    try:
                        self._json(200, self._lessons().overview((parse_qs(urlsplit(self.path).query).get("folder") or [""])[0][:1000]))
                    except LessonsError as e:
                        self._json(400, {"error": {"type": "lessons", "message": str(e)}})
            elif path == "/api/wallet":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the vault is shown only on the PC the server runs on"}})
                    self._json(200, self._wallet().overview())
            elif path == "/api/permission-level":
                if self._authorized():
                    self._permission_level(False)
            elif path == "/api/telegram":
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the Telegram settings are shown only on the PC the server runs on"}})
                    self._json(200, self._telegram().overview())
            elif path in ("/api/websearch", "/api/websearch/plan", "/api/websearch/job", "/api/websearch/custom"):
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the web search settings are shown only on the PC the server runs on"}})
                    query = parse_qs(urlsplit(self.path).query)
                    try:
                        api = self._websearch()
                        self._json(200, api.overview() if path == "/api/websearch" else api.plan((query.get("provider") or [""])[0]) if path == "/api/websearch/plan"
                                   else api.custom_lists() if path == "/api/websearch/custom" else api.job((query.get("id") or [""])[0]))
                    except WebSearchError as e:
                        self._json(404 if e.code == "not_found" else 400, {"error": {"type": "websearch", "code": e.code, "message": str(e)}})
            elif path == "/api/personas" or path.startswith("/api/personas/"):
                if self._authorized():
                    self._personas_get(path)
            elif path == "/api/persona-names":                                  # the menu of a phone's chat: names and kind only, never what a personality says
                if self._authorized():
                    if not self._local_or_device():
                        return self._json(403, {"error": {"type": "forbidden", "message": "the names of the personalities are shown on this PC and to a phone with its key"}})
                    self._json(200, self._personas().names())
            elif path == "/api/rag" or path.startswith("/api/rag/"):
                if self._authorized():
                    self._rag_route(path, "GET")
            elif voice_rag_api.handles(path):
                if self._authorized():
                    self._voice_rag_route("GET")
            elif path in (vram_api.LEASES, vram_api.SETTINGS):
                if self._authorized():
                    vram_api.get(self, svc, path)
            elif path == heavy_api.BASE:
                if self._authorized():
                    heavy_api.get(self, svc)
            elif path == media_api.PATH:
                if self._authorized():
                    media_api.get(self)
            elif path in ("/api/voice/gateway", "/api/voice/gateway/ws"):      # the phone's way to the voice gateway (serve/voice_gateway_relay.py)
                if self._authorized():
                    if not self._local_or_device():
                        return self._json(403, {"error": {"type": "forbidden", "message": "the voice gateway is reached from this PC or from a phone with its key, with phones turned on"}})
                    if path.rsplit("/", 1)[-1] == "ws":
                        given = self.headers.get("Authorization", "")[7:].strip() or self.headers.get("x-api-key", "")
                        keys = getattr(svc, "keys", None)
                        voice_gateway_relay.relay(self, (lambda: bool(svc.api_key and key_matches(given, svc.api_key)) or (keys is not None and keys.verify(given) is not None)) if self.remote_listener else None,
                                                  client=f"key:{self._key_row['id']}" if self._key_row else "master" if self.remote_listener else "this-pc")
                    else:
                        self._json(200, voice_gateway_relay.info([{"slug": x["slug"], "name": x["name"]} for x in self._personas().store.list()]))     # names only: a phone may choose one, not read it
            elif path == "/api/voice/stt-web" or path.startswith("/api/voice/stt-web/"):     # what a browser needs to recognize speech by itself (serve/voice_stt_web.py)
                found = voice_stt_web.resolve(path[len("/api/voice/stt-web/"):]) if path != "/api/voice/stt-web" else None
                if path == "/api/voice/stt-web":
                    self._json(200, voice_stt_web.info())
                elif found is None:
                    self._json(404, {"error": {"type": "not_found", "message": "not one of the files of the browser's speech recognition, or not installed (python -m serve.voice_stt_web install)"}})
                else:
                    self._send_static_file(*found)
            elif path == voice_avatar.BASE or path.startswith(voice_avatar.BASE + "/"):      # the avatar: settings, the preview stream, a portrait (serve/voice_avatar.py)
                if self._authorized():
                    voice_avatar.get(self, path)
            elif path in ("/api/voice/models", "/api/voice/download/plan", "/api/voice/download/status", "/api/voice/service", "/api/voice/functions", "/api/voice/brain", "/api/voice/telephony", "/api/voice/meetings", "/api/voice/interruptions", "/api/voice/language", "/api/voice/calls", "/api/voice/connector", "/api/voice/dictation", "/api/voice/stt-clients", "/api/voice/engines", "/api/voice/learn", "/api/voice/custom-words", "/api/voice/wake", "/api/voice/zonos3", "/api/voice/clone-engine", "/api/voice/speech-params"):
                if self._authorized():
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the voice models and service are shown only on the PC the server runs on"}})
                    self._voice_get(path, parse_qs(urlsplit(self.path).query))
            elif path == "/api/connect":
                if self._authorized():
                    self._app_connect(False)
            elif path == "/api/mcp/auth":
                if self._authorized():
                    self._json(200, self._mcp_auth().overview())
            elif path == "/api/mcp/auth/callback":
                self._mcp_callback()
            elif path == "/api/context/patterns":
                if self._authorized():
                    self._json(200, context_patterns_catalog())
            elif path in ("/api/attachments", "/api/outputs") or path.startswith(("/api/attachments/", "/api/outputs/")):
                if self._authorized():
                    self._files_get(path)
            elif path == "/api/export/formats":
                if self._authorized():
                    self._json(200, {"formats": mdexport.formats((parse_qs(urlsplit(self.path).query).get("lang") or ["en"])[0])})
            elif path == "/api/llm":
                if self._authorized():
                    self._json(200, self._llm().overview())
            elif path == "/api/llm/answering":
                if self._authorized():
                    self._json(200, self._llm().answering())
            elif path == "/api/decision":
                if self._authorized():
                    self._json(200, self._decision().overview())
            elif path in ("/api/decision/download/plan", "/api/decision/download/status"):
                if self._authorized():
                    self._decision_get(path, parse_qs(urlsplit(self.path).query))
            elif path == "/api/planner/settings" or path == "/api/plans" or path.startswith("/api/plans/"):
                if self._authorized():
                    self._plans_get(path)
            elif path == "/api/prefs":
                self._json(200, self._prefs())
            elif path == "/api/session":
                # with an API key set the page gets its change secret here, after the key is typed; a page cannot send the key on a navigation
                if not svc.api_key:
                    self._json(404, {"error": {"message": "not found"}})
                elif self._authorized():
                    if not self._page_may_change_things(navigation=False):
                        return self._json(403, {"error": {"type": "forbidden", "message": "the change secret is given only to the page on this PC"}})
                    body = b"{}"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Set-Cookie", self._control_cookie_header())
                    self.end_headers()
                    self.wfile.write(body)
            elif path == "":
                # the page opens in the user's language (serve/lang.py) unless this browser chose another
                code = lang_mod.lang()
                page = web_files.page()                         # its web/NAME references carry the file's hash
                if page is None:
                    return self._json(404, {"error": {"message": "not found"}})
                body = page.body.replace(b'<html lang="en">', f'<html lang="{code}" data-server-lang="{code}">'.encode(), 1)
                if not self.remote_listener:
                    body = gui_editor.add_to(body)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Security-Policy", frame_ancestors(getattr(svc, "trusted_origins", ())))
                if self._page_may_change_things(navigation=True):   # the page changes things with this; its own code never reads it
                    self.send_header("Set-Cookie", self._control_cookie_header())
                self.end_headers()
                self.wfile.write(body)
            elif path in ("/health", "/api/health"):
                if router.registering and not router.services:
                    return self._json(503, {"status": "starting", "service": "tadamoo", "api_key": bool(svc.api_key),
                                            "startup": router.registry.status()}, {"Retry-After": str(RETRY_AFTER_S)})
                load = svc.load_progress()
                body = {"status": "ok", "max_context": svc.engine.max_context, "model": svc.model,
                        "percent": load.get("percent") if load else None,
                        "images": svc.vision is not None, "api_key": bool(svc.api_key),
                        "loaded": svc.loaded(), "loading": svc.loading, "standby": bool(getattr(svc, "standby", False)),
                        "engine_port": None if self.remote_listener else getattr(svc, "engine_port", 0) or None,
                        "engine_installed": bool(getattr(svc, "engine_installed", True)), "web": bool(getattr(svc, "web", True)),
                        # a test server (--mock-engine): the scripts and the app never take it for TaDaMoo
                        "mock": type(svc.engine).__name__ == "MockEngine"
                        or bool(getattr(getattr(svc, "supervisor", None), "mock", False)),
                        "service": "tadamoo", "swap": router.swap_status(), **router.extra_fields()}
                if svc.loading and getattr(svc, "health_loading_503", False):
                    # --health-loading 503: a proxy in front takes any 200 as ready; this is the load, in the shape it reads
                    pct = body["percent"]
                    message = {"ngram": "loading the n-gram table", "wake": "waking the model"}.get(
                        (load or {}).get("kind"), "loading the model's weights")
                    return self._json(503, {**body, "status": "loading",
                                            "progress": pct / 100.0 if isinstance(pct, (int, float)) else None,
                                            "message": message},
                                      {"Retry-After": str(HEALTH_RETRY_AFTER_S)})
                self._json(200, body)
            elif path == "/status":
                if not self._authorized():                  # it shows the last answer's tail
                    return
                with svc.status_lock:
                    s = dict(svc.status)
                    live = list(svc.live_reqs.values())
                    if live:                          # batch mode: self.status is a start-time copy;
                        st = dict(live[-1][0])        # serve the newest request
                        st.setdefault("started", svc.status.get("started"))
                        s.update(st)
                    elif not s.get("busy"):           # no request running: a finished copy is stale
                        s.update(phase=None, generated=0)
                    # the rate belongs to the service, as in metrics(): any running request decoding,
                    # though the one shown may still be reading its prompt
                    decoding = any(st.get("first_token") is not None for st, _ in live) or                                (not live and s.get("first_token"))
                now = time.time()
                if s.get("busy"):
                    s["elapsed_s"] = round(now - s["started"], 1)
                    if decoding:
                        s["tokens_per_s"] = round(svc._tok_s(), 1)
                        s["tokens_per_s_mean"] = round(svc._tok_s_mean(), 1)
                for k in ("started", "first_token"):
                    s.pop(k, None)
                self._json(200, s)
            elif path in ("/v1/models", "/models") and getattr(svc, "engine_port", 0) and external_agent.wants(self, "/v1/chat/completions"):
                if self._authorized():                       # a program outside TaDaMoo: its answers come from the agent
                    self._json(200, external_agent.models(model_list.wants_anthropic(self.headers)))
            elif engine_host.HOST.active() and (path in engine_host.PROXIED_GET or path.startswith(("/v1/models/", "/models/"))):
                if self._authorized():                       # another engine is loaded: its answer, relayed
                    engine_host.HOST.forward(self, "GET", self.path)
            elif path in ("/v1/models", "/models") and (not router.one_name or router.registry is not None):
                if self._authorized():                       # every configured model, loaded or not
                    models_ = router.models()
                    self._json(200, {"object": "list", "data": models_, "models": models_})
            elif path.startswith(("/v1/models/", "/models/")) and (not router.one_name or router.registry is not None):
                if self._authorized():
                    self._one_model(path.split("/models/", 1)[1])
            elif path in ("/v1/models", "/models"):
                if self._authorized():                       # the served model and the folders' others (model_list)
                    local = model_list.is_loopback(self.server.server_address[0])
                    self._json(200, model_list.anthropic_list(svc, local) if model_list.wants_anthropic(self.headers)
                               else model_list.openai_list(svc, local))
            elif path.startswith(("/v1/models/", "/models/")):
                if self._authorized():
                    local = model_list.is_loopback(self.server.server_address[0])
                    anthropic = model_list.wants_anthropic(self.headers)
                    model_id = unquote(path.split("/models/", 1)[1])
                    m = model_list.find(svc, model_id, local)
                    if m is None:
                        self._json(404, model_list.not_found(model_id, anthropic))
                    else:
                        self._json(200, model_list.anthropic_one(m) if anthropic else m)
            elif path == "/props":
                if self._authorized():
                    self._props()
            elif path == "/slots":
                if self._authorized():
                    self._json(200, router.slot_rows(router.shown()))
            elif path == "/api/extra/version":
                self._json(200, {"result": "KoboldCpp", "version": "1.122.1-basalt-raw"})
            elif path == "/v1/status":
                if self._authorized():
                    status = svc.v1_status() if router.services else {"service": "tadamoo"}
                    startup = {"startup": router.registry.status()} if router.registry is not None else {}
                    build = router.build()
                    self._json(200, {**status, "engine": build["version"] if build else None, "models": router.models(), "swap": router.swap_status(), **startup,
                                     **router.extra_fields()})
            elif path in POST_ONLY_PATHS:
                self._json(405, {"error": {"type": "invalid_request_error",
                                           "message": f"{path} answers a POST, not a GET"}}, headers={"Allow": "POST"})
            else:
                family = unimplemented_family(path)           # a GET on an unserved family, like the POSTs beside it
                if family is None:
                    self._json(404, {"error": {"message": "not found"}})
                elif self._authorized():
                    self._unsupported(family)

        def _unsupported(self, family: str) -> None:
            """The 501 for an OpenAI family this server does not implement, naming what it does serve."""
            self._json(501, {"error": {"type": "unsupported", "param": None, "code": "unsupported_endpoint",
                                       "message": f"{family} is not implemented: this server serves /v1/chat/completions, /v1/completions, /v1/responses and /v1/messages"}})

        def _discard_body(self, limit: int = 4 << 20) -> None:
            """Read and drop a request body that will not be used, so the client can finish sending it and read
            the answer instead of seeing the connection reset (what Windows does to an unread body)."""
            if self._held_body is not None or getattr(self, "_body_read", False):     # already read
                return
            timeout = self.connection.gettimeout()
            self.connection.settimeout(DRAIN_BODY_S)
            self.rfile.raw.deadline = time.monotonic() + DRAIN_BODY_S      # a body that drips holds the refusal this long in all
            try:
                self._body(limit=limit)
            except (BadBody, OSError, ValueError):
                self.close_connection = True
            finally:
                self.rfile.raw.deadline = None
                self.connection.settimeout(timeout)

        @starting_guard
        def do_POST(self):
            if a2a_server.owns(request_path(self.path)):
                return a2a_server.handle(self, "POST", request_path(self.path), self._agent_sessions, self._body)
            if request_path(self.path) in ("/api/outbox", "/api/outbox/ack"):
                return outbox_api.post(self, request_path(self.path), self._body)
            if request_path(self.path) == "/api/outbox/box":
                return self._outbox_box(lambda: outbox_api.box_post(json_request(self._body(1 << 17) or b"{}")))
            if router.paused and request_path(self.path) == "/models/load":    # a paused server loads nothing, whichever route would take it
                self._discard_body()
                return self._starting(ServerPaused("the server is paused; POST /wake before loading a model"))
            if (self.engine_listener or not self._router_model_route()) and self._compat():
                return
            if not self._authorized():
                self._discard_body()
                return
            path = request_path(self.path)   # clients post /v1/messages?beta=true
            if path.startswith("/api/") and path not in CONTROL_PATHS and not self._write_secret():
                return
            if path == "/api/settings":
                self._settings_post()
                return
            if path == "/api/control-secret":
                self._control_secret_post()
                return
            if path == "/api/gui-editor/save" and gui_editor.here() and not self.remote_listener:
                return gui_editor.save(self)
            if path == "/api/tasks":
                try:
                    req = json_request(self._body(1 << 16) or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    task_id = req.get("id")
                    if not task_id:
                        raise ValueError("task 'id' is required")
                    board = _board_for(req.get("project"))
                    if req.get("action", "record") == "close":
                        board.report(task_id, "closed")
                        self._json(200, {"status": "closed", "id": task_id})
                    else:
                        children, metadata = req.get("children"), req.get("metadata")
                        saved = board.report(task_id, req.get("status", "running"), str(req.get("result", "")), children if isinstance(children, list) else None,
                                             metadata if isinstance(metadata, dict) else None, str(req.get("session") or ""))
                        self._json(200, {"status": "ended" if saved is None else "ok", "task": saved})
                except BadBody as e:
                    self._json(e.status, {"error": {"message": str(e)}})
                except (ValueError, TypeError) as e:
                    self._json(400, {"error": {"message": str(e)}})
                return
            if path.startswith("/api/remote/"):
                self._remote_post(path)
                return
            if path.startswith("/api/agent/"):
                self._agent_post(path)
                return
            if path == "/api/routines" or path.startswith("/api/routines/"):
                self._routines_post(path)
                return
            if path in ("/api/file-owners/set", "/api/file-owners/remove"):
                self._file_owners_post(path)
                return
            if path in ("/api/sessions-base/check", "/api/sessions-base/move"):
                self._sessions_base_post(path)
                return
            if path == "/api/personal-skills" or path.startswith("/api/personal-skills/"):
                self._pskills_post(path)
                return
            if path.startswith("/api/import/"):
                self._import(path, True)
                return
            if path.startswith("/api/skills/"):
                self._skills(path, True)
                return
            if path.startswith("/api/register/"):
                self._register(path, True)
                return
            if path.startswith("/api/llm/"):
                self._llm_post(path)
                return
            if path.startswith("/api/decision/"):
                self._decision_post(path)
                return
            if path.startswith("/api/setup/"):
                self._setup_post(path)
                return
            if path == "/api/attachments" or (path.startswith("/api/attachments/") and path.rsplit("/", 1)[-1] == "remove"):
                self._attachments_post(path)
                return
            if path in ("/api/connectors/providers", "/api/connectors/review", "/api/connectors/install", "/api/connectors/uninstall", "/api/connectors/settings",
                        "/api/connectors/configure", "/api/connectors/updates", "/api/connectors/update", "/api/connectors/nvidia/install",
                        "/api/connectors/accounts/add", "/api/connectors/accounts/remove", "/api/connectors/accounts/default", "/api/connectors/configure/ask",
                        "/api/connectors/update/plan", "/api/connectors/update/apply", "/api/connectors/github-token"):
                self._connectors_post(path)
                return
            if path in ("/api/contacts/categories", "/api/contacts/types", "/api/contacts/groups", "/api/contacts/items",
                        "/api/contacts/voice"):
                self._contacts_post(path)
                return
            if path == "/api/darkweb" or path.startswith("/api/darkweb/"):
                self._darkweb(path)
                return
            if path.startswith("/api/capabilities/"):
                self._capabilities_post(path)
                return
            if path == "/api/billion-context":
                self._billion_context_post()
            if path == "/api/side-uses":
                self._side_uses_post()
                return
            if path == "/api/language-check" or path.startswith("/api/language-check/"):
                self._language_check_post(path)
                return
            if path.startswith("/api/netwatch/"):
                self._netwatch(path, True)
                return
            if path == "/api/components/install":
                self._components(path, True)
                return
            if path in ("/api/installs", "/api/installs/cancel"):
                self._installs(path, True)
                return
            if path.startswith("/api/rea/"):
                self._rea(path, True)
                return
            if path.startswith("/api/llamacpp/"):
                self._llamacpp(path, True)
                return
            if path.startswith("/api/canary/"):
                self._canary(path, True)
                return
            if path.startswith("/canary/"):
                self._canary_gui("POST")
                return
            if path in ("/api/knowledge", "/api/knowledge/wiki-check"):
                self._knowledge_post(path)
                return
            if path == "/api/intake":
                self._intake_post()
                return
            if path == "/api/gate":
                self._gate_post()
                return
            if path == "/api/terminal":
                self._terminal_post()
                return
            if path == "/api/coding":
                self._coding_post()
                return
            if path == "/api/connect":
                self._app_connect(True)
                return
            if path in ("/api/mcp/auth/start", "/api/mcp/auth/signout", "/api/mcp/auth/client"):
                self._mcp_auth_post(path)
                return
            if path.startswith("/api/wallet/"):
                self._wallet_post(path)
                return
            if path == "/api/authenticator/offer":
                self._authenticator_offer()
                return
            if path.startswith("/api/websearch/"):
                self._websearch_post(path)
                return
            if path.startswith("/api/telegram/"):
                self._telegram_post(path)
                return
            if path == "/api/permission-level":
                self._permission_level(True)
                return
            if path == "/api/personas" or path.startswith("/api/personas/"):
                self._personas_post(path)
                return
            if path.startswith("/api/rag/"):
                self._rag_route(path, "POST")
                return
            if voice_rag_api.handles(path):
                self._voice_rag_route("POST")
                return
            if path == vram_api.SETTINGS or path == vram_api.LEASE or path.startswith(vram_api.LEASE + "/"):
                vram_api.post(self, svc, path)
                return
            if path.startswith(heavy_api.BASE + "/"):
                heavy_api.post(self, svc, path)
                return
            if path == media_api.PATH:
                media_api.post(self)
                return
            if path == voice_avatar_ensure.PATH:                 # the avatar loads when asked for: this PC or a phone with its key
                voice_avatar_ensure.post(self, svc)
                return
            if path == voice_avatar.BASE or path.startswith(voice_avatar.BASE + "/"):
                voice_avatar.post(self, path)
                return
            if path == voice_zonos3.PATH:                          # a clip to clone a ZONOS3-Mini voice from: relayed to the service unread
                voice_zonos3.post(self)
                return
            if path == voice_clone_sample.PATH:                    # a sample to clone a voice from (XTTS v2, Qwen3-TTS): relayed to the service unread
                voice_clone_sample.post(self)
                return
            if path == voice_phone_call.PATH:                     # a call the person places from the phone app: its origin comes from the channel
                voice_phone_call.post(self, svc)
                return
            if path.startswith("/api/voice/"):
                self._voice_post(path)
                return
            if path.startswith("/api/memories/") or path.startswith("/api/diary/"):
                self._memories_post(path)
                return
            if path.startswith("/api/lessons/"):
                self._lessons_post(path)
                return
            if path.startswith("/api/learned/"):
                self._learned_post(path)
                return
            if path == "/api/cli/render":                       # an answer's Markdown coloured for a terminal (tadamoo/cli_render.py)
                if self._authorized():
                    try:
                        req = json_request(self._body(1 << 22) or b"{}")
                    except BadBody as e:
                        return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                    from tadamoo import cli_render
                    self._json(200, {"ansi": cli_render.render(req.get("text"), req.get("width"), req.get("accent") or cli_render.DEFAULT_ACCENT, req.get("theme"))})
                return
            if path == "/api/next-steps":
                self._persistence_post(nextsteps.FILE, "next-steps")
                return
            if path == "/api/self-limits":
                self._persistence_post(f"{selflimits.DIR}/{selflimits.SWITCH}", "self-limits")
                return
            if path == "/api/self-limits/decide":
                self._self_limit_decide()
                return
            if path in ("/api/self-limits/study", "/api/self-limits/proposal"):
                self._self_limit_study(path.rsplit("/", 1)[1])
                return
            if path == "/api/self-limits/copy":
                self._self_copy_post()
                return
            if path == "/api/technical-session":
                self._technical_session_post()
                return
            if path == "/api/persistence":
                self._persistence_post()
                return
            if path == "/api/past/chat":
                self._past_chat_post()
                return
            if path == "/api/past/forget":
                self._past_forget_post()
                return
            if path == "/api/diagram/fix":
                self._diagram_fix_post()
                return
            if path == "/api/changes/review":
                if not settings.is_loopback(self.client_address[0]):
                    self._discard_body()
                    self._json(403, {"error": {"type": "forbidden",
                                               "message": "changes can be reviewed only from the PC the server runs on"}})
                    return
                try:
                    req = json_request(self._body(1 << 12) or b"{}")
                    if not isinstance(req, dict) or not isinstance(req.get("id"), str):
                        raise ValueError("send the change's id and an action")
                    self._json(200, {"edit": _CHANGES.review_action(req["id"], req.get("action", ""), req.get("block"))})
                except review_mod.ReviewError as e:
                    self._json(409, {"error": {"type": "review", "message": str(e)}})
                except BadBody as e:
                    self._json(e.status, {"error": {"message": str(e)}})
                except (ValueError, TypeError) as e:
                    self._json(400, {"error": {"message": str(e)}})
                return
            if path == "/api/changes":
                try:
                    req = json_request(self._body(4 << 20) or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    if req.get("clear"):
                        _CHANGES.clear()
                        self._json(200, {"cleared": True})
                    else:
                        self._json(200, _CHANGES.add(req.get("edits", [])))
                except BadBody as e:
                    self._json(e.status, {"error": {"message": str(e)}})
                except (ValueError, TypeError) as e:
                    self._json(400, {"error": {"message": str(e)}})
                return
            if path == "/api/planner/settings" or path == "/api/plans" or path.startswith("/api/plans/"):
                self._plans_post(path)
                return
            if path in ("/api/smarthome", "/api/smarthome/camera-test", "/api/smarthome/watch", "/api/smarthome/switch", "/api/alerts"):
                if self._authorized():
                    self._smarthome_post(path)
                return
            if path.startswith("/api/actions/"):
                if self._authorized():
                    self._actions_post(path)
                return
            if path in ("/api/network", "/api/network/test"):
                self._network_post(path)
                return
            if path in ("/api/a2a", "/api/a2a/keys", "/api/a2a/keys/auth", "/api/a2a/keys/delete", "/api/a2a/sets", "/api/a2a/sets/delete"):
                self._a2a_post(path)
                return
            if path == "/api/health/ingest":
                self._health_post()
                return
            if path == "/api/server-key":
                self._server_key_post()
                return
            if path == "/api/admin/restart":
                self._admin_restart_post()
                return
            if path == "/api/admin/voice-service/restart":
                self._admin_voice_restart_post()
                return
            if path == "/api/admin/engine":
                self._admin_engine(True)
                return
            if path in ("/api/computer", "/api/computer/install"):
                self._computer_post(path)
                return
            if path == "/api/export":
                self._export_post()
                return
            if path == "/api/chat/context":
                self._chat_context()
                return
            if path == "/api/chat/abstract":
                self._chat_abstract()
                return
            if path == "/api/chat/code-abstract":
                self._chat_code_abstract()
                return
            if path == "/api/summarize":
                self._summarize()
                return
            if path == "/api/reqlog/clear":
                self._reqlog_clear()
                return
            if path.startswith("/api/loader/"):
                self._loader_post(path[len("/api/loader/"):])
                return
            if path.startswith("/api/wizard/"):
                self._wizard_post(path[len("/api/wizard/"):])
                return
            if path == "/api/prefs":   # the user's language and the RAM/commit share kept free: this PC's, every page's
                if not settings.is_loopback(self.client_address[0]):
                    self._json(403, {"error": {"type": "forbidden",
                                               "message": "preferences can be changed only from the PC the server runs on"}})
                    return
                try:
                    req = json_request(self._body(1 << 16) or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError('send {"lang": "it" | "en" | null} and/or {"free_share": 0.15}')
                    share = loader.check_free_share(req["free_share"]) if "free_share" in req else None
                    if "commit_counts_page_file_max" in req:
                        if not isinstance(req["commit_counts_page_file_max"], bool):
                            raise ValueError("commit_counts_page_file_max: true or false")
                        loader.save_machine_settings({"commit_counts_page_file_max": req["commit_counts_page_file_max"]})
                    if "lang" in req or ("free_share" not in req and "commit_counts_page_file_max" not in req):     # an empty body is "auto", as before
                        lang_mod.set_lang(req.get("lang"))
                    if share is not None:
                        loader.save_machine_settings({"free_share": share})
                    self._json(200, self._prefs())
                except BadBody as e:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                except ValueError as e:
                    self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if path == "/api/profiles":
                self._profiles_post()
                return
            if path.startswith("/api/inference/component/"):
                self._inference(path, post=True)
                return
            if path.startswith("/api/mods/"):
                self._mods(path, post=True)
                return
            if path.startswith("/api/models/"):
                self._models_post(path[len("/api/models/"):])
                return
            if path.startswith("/api/bench/") and path[len("/api/bench/"):] in BENCH_ACTIONS:
                self._benchmarks_post(path[len("/api/bench/"):])
                return
            if path.startswith("/api/bench/"):
                self._bench_post(path[len("/api/bench/"):])
                return
            own_what = OWN_PAGE_ROUTES.get(path)
            if own_what is not None and not self._own_page(own_what):
                return
            if path in CLIENT_CONTROL and not self._client_control():
                return
            if path in (*CONTROL_PATHS, "/load", "/unload", "/api/monitor/clear") and not self._control_body():     # these answer here and never read the body again
                return
            if path == "/api/monitor/clear":                 # forget the finished requests of the monitor; the ones running stay
                return self._json(200, monitor.clear(router.services))
            # this PC and the secret of this server: an application that only knows the API key must not control the model
            if path in CONTROL_PATHS and not (self._control_local() and self._control_secret()):
                return
            if path == "/api/control/unload" and engine_host.HOST.active():
                engine_host.HOST.stop()
                self._json(200, {"status": "unloaded"})
                return
            if path in ("/api/control/unload", "/unload"):   # unload between requests
                try:
                    r = router.unload(router.shown())
                except EngineStuck as e:
                    self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                    return
                self._json(409 if r == "busy" else 200, {"status": r})
                return
            if path == "/api/control/load" and engine_host.HOST.active():
                st = engine_host.HOST.status()
                self._json(200 if st["phase"] == "running" else 503, {"status": "loaded" if st["phase"] == "running" else st["phase"]})
                return
            if path in ("/api/control/load", "/load"):       # load ahead of a request
                svc.bind(router.shown())
                try:
                    self._take_turn()
                    router.load(router.shown())
                    self._json(200, {"status": "loaded"})
                except (GpuBusy, EngineDied, EngineStarting, EngineStuck) as e:
                    self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                except ServerPaused as e:
                    self._starting(e)
                except ClientGone:
                    pass
                finally:
                    self._end_turn()
                return
            if path in engine_host.CONTROL_POST and engine_host.HOST.status()["phase"] == "running":
                return self._hosted_control(path) if self._own_page("the running engine's VRAM can be changed") else None
            if path in ("/sleep", "/wake", "/pause", "/v1/load", "/v1/unload", "/models/load", "/models/unload"):
                self._model_control(path)
                return
            if getattr(svc, "engine_port", 0) and external_agent.wants(self, path):      # a program outside TaDaMoo: the agent answers it (the model is on the engine port)
                try:
                    raw = self._body()
                except BadBody as e:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                    return
                external_agent.answer(self, path, raw, self._agent_sessions())
                return
            if path == "/v1/chat/completions" and not (self.remote_listener or self.engine_listener) and billion_context.wants(self.headers):
                try:
                    raw = self._body()
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                if billion_context.forward(self, raw, billion_context.get().server_port):
                    return
                self._held_body = raw                         # not handed over: answered here, from the body already read
            if path == "/v1/chat/completions" and not self.engine_listener and heavy_forward.function_of(self) == "voice":      # its quick jobs, when the technical session is on a provider
                try:
                    raw = self._held_body if self._held_body is not None else self._body()
                except BadBody as e:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                    return
                self._llm()
                job = technical.voice_job(svc, raw)
                if job is not None:
                    technical.answer_voice(self, svc, job)
                    return
                self._held_body = raw
            if path in engine_host.PROXIED_POST and engine_host.HOST.active():
                try:
                    raw = self._held_body if self._held_body is not None else self._body()
                except BadBody as e:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                    return
                engine_host.HOST.forward(self, "POST", self.path, raw)
                return
            if path == "/v1/chat/completions" and not self.engine_listener and heavy_forward.wants(self, svc):   # the Chat page while a heavy job has the local model out
                try:
                    raw = self._held_body if self._held_body is not None else self._body()
                except BadBody as e:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                    return
                if heavy_forward.forward(self, svc, raw):
                    return
                self._held_body = raw
            trace = None
            if path in API_PATHS and svc.reqlog.enabled:
                trace = self.trace = svc.request_ctx.trace = RequestTrace(
                    svc, path, "POST", ":".join(str(x) for x in self.client_address[:2]))
            try:
                stream_lines = None
                if path == "/v1/completions/stream":
                    req, stream_lines = stream_request(self)     # the first NDJSON line; the rest streams in
                else:
                    raw = (self._held_body if self._held_body is not None else self._body()) or b"{}"
                    try:
                        req = json_request(raw)
                        if not isinstance(req, dict):
                            raise ValueError("send a JSON object")
                    except ValueError:
                        if trace is not None:
                            trace.request(raw=raw)
                        raise
                if trace is not None:
                    trace.request(req)
                if path.startswith("/v1/responses/"):        # nothing is stored
                    self._json(404, responses_error_body("this server keeps no responses (stateless); send the "
                                                         "whole conversation to POST /v1/responses", code="not_found"))
                    return
                if path in ("/api/pricing", "/api/totals-reset"):
                    # A model change since the dialog opened must not redirect an edit to another account.
                    if "model" in req:
                        name = req["model"]
                        if not isinstance(name, str) or not name.strip():
                            raise ValueError("model: a non-empty model name")
                        router.await_model(name)
                        shown = next((x for x in list(router.services) if x.model == name), None)
                        if shown is None:
                            self._json(404, {"error": {"message": "model not found"}})
                            return
                    else:
                        shown = router.shown()
                if path == "/api/pricing":
                    updates: dict[str, float | None] = {}
                    for field in ("cost_input_per_million", "cost_output_per_million",
                                  "cost_cache_write_per_million", "cost_cache_hit_per_million"):
                        if field in req:
                            v = req[field]
                            if v is not None:
                                if isinstance(v, bool) or not isinstance(v, (int, float)):
                                    raise ValueError(f"{field}: a number or null")
                                if not math.isfinite(v):
                                    raise ValueError(f"{field}: a finite number or null")
                                if v < 0:
                                    raise ValueError(f"{field}: a non-negative number or null")
                            updates[field] = float(v) if v is not None else None
                    from serve.totals import totals_with_cost
                    with shown.status_lock:
                        for attr, val in updates.items():
                            setattr(shown, attr, val)
                        if shown.totals_path:
                            shown._save_totals()
                        totals = {"since": int(shown.totals_since), "requests": shown.requests_done, **shown.totals}
                        totals_with_cost(totals, shown.cost_input_per_million, shown.cost_output_per_million,
                                         shown.cost_cache_write_per_million, shown.cost_cache_hit_per_million)
                    self._json(200, {"status": "ok", "changed": list(updates), "totals": totals})
                    return
                if path == "/api/totals-reset":
                    if not shown.totals_path:
                        self._json(400, {"error": {"message": "no totals file configured"}})
                        return
                    from serve.totals import totals_reset_file
                    with shown.status_lock:
                        prev = totals_reset_file(shown.totals_path)
                        shown.totals = {"prompt": 0, "reused": 0, "written": 0, "prompt_ms": 0.0, "decode_ms": 0.0}
                        shown.requests_done = 0
                        shown.totals_since = time.time()
                        shown._save_totals()
                    self._json(200, {"status": "reset", "previous": str(prev) if prev else None})
                    return
                if path == "/v1/answer_now":                 # close a running request's thinking and let it answer
                    rid = req.get("request_id")
                    if rid is not None and not isinstance(rid, str):
                        raise ValueError("request_id: a string")
                    try:
                        self._json(200, live_requests.answer_now(rid, None if rid else self._session_id(req)))
                    except AnswerNowRefused as e:
                        self._json(e.status, e.body())
                    return
                if path == "/v1/vram":                       # resize the VRAM reserve
                    r = req.get("reserve_mib")
                    if r is not None and (isinstance(r, bool) or not isinstance(r, int) or r < 0):
                        raise ValueError("reserve_mib: a whole number of MiB (0 or more), or null for the start's")
                    try:
                        out = router.vram(r)
                        self._json(202 if out.get("status") == "pending" else 200, out)
                    except EngineDied as e:
                        self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                    return
                if path == "/v1/trace":                      # a flight recorder dump (--trace-ring), also mid-decode
                    try:
                        self._json(200, router.trace())
                    except TimeoutError as e:
                        self._json(504, {"error": {"type": "server_error", "message": str(e)}})
                    except EngineDied as e:
                        self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                    except ValueError as e:
                        self._json(409, {"error": {"type": "server_error", "message": str(e)}})
                    return
                if path == "/v1/cache/clear":                # empty the conversation cache's RAM and disk tiers
                    try:
                        self._json(200, router.clear_cache())
                    except TimeoutError as e:
                        self._json(504, {"error": {"type": "server_error", "message": str(e)}})
                    except EngineDied as e:
                        self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                    except ValueError as e:
                        self._json(409, {"error": {"type": "server_error", "message": str(e)}})
                    return
                if path in MODEL_POST and not self._route_model(path, req):
                    return
                if path in ("/v1/chat/completions", "/v1/messages", "/v1/responses"):
                    svc.monitor.begin(path, req)
                svc.request_ctx.path = path
                svc.request_ctx.model = req.get("model") if isinstance(req.get("model"), str) else None
                svc.request_ctx.function = heavy_forward.function_of(self)
                svc.request_ctx.session = self._session_id(req) or ""       # who the call is for, in the usage log (tadamoo/calltag.py)
                svc.request_ctx.request = (self.headers.get(calltag.HEADER_REQUEST) or "").strip()[:40]
                if path in ("/v1/chat/completions", "/v1/completions", "/v1/messages", "/v1/responses") and router.one_name:
                    # a listed model that is not loaded: say so instead of answering with the loaded one
                    refused = model_list.refusal(svc, req.get("model"),
                                                 model_list.is_loopback(self.server.server_address[0]))
                    if refused:
                        self._json(404, model_list.refused_body(
                            refused, "anthropic" if path == "/v1/messages" else "openai"))
                        return
                with document_sources(svc.image_sources):      # a document by URL or path is read as an image is
                    responses = path == "/v1/responses"
                    if responses or path in ("/v1/chat/completions", "/v1/messages", "/v1/messages/count_tokens"):
                        cache = svc.image_ids
                        if cache.requested(req, responses=responses):
                            scope, self._image_session = image_owner(self.headers, svc.api_key)
                            req = cache.request(req, scope, svc.vision, svc.image_sources, responses=responses)
                    if path == "/v1/responses":
                        self._responses(req)
                    elif path == "/v1/chat/completions":
                        self._openai(req)
                    elif path == "/v1/completions":
                        self._completions(req)
                    elif path == "/v1/completions/stream":
                        self._completions_stream(req, stream_lines)
                    elif path == "/api/v1/generate" or path == "/api/extra/generate/stream":
                        self._kobold_generate(req)
                    elif path == "/api/extra/tokencount":
                        text = req.get("prompt")
                        if not isinstance(text, str):
                            raise ValueError("prompt: a string")
                        self._json(200, {"results": [{"value": len(svc.tok.encode(replace_surrogates(text), parse_special=True))}]})
                    elif path == "/v1/messages":
                        self._anthropic(req)
                    elif path == "/v1/messages/count_tokens":
                        self._count_tokens(req)
                    elif path == "/tokenize":
                        self._tokenize(req)
                    elif path == "/detokenize":
                        self._detokenize(req)
                    elif path == "/apply-template":
                        self._apply_template(req)
                    else:
                        family = unimplemented_family(path)   # a family with no route here is not an unknown URL
                        if family is not None:
                            self._unsupported(family)
                        elif path.startswith("/v1/"):         # OpenAI's own shape, which clients parse
                            self._json(404, {"error": {"type": "invalid_request_error", "param": None,
                                                       "code": "unknown_url", "message": f"Invalid URL (POST {path})"}})
                        else:
                            self._json(404, {"error": {"message": "not found"}})
            except EngineError as e:                         # the engine failed: not the request's fault
                if path == "/v1/responses":
                    self._json(500, responses_error_body(str(e), "server_error", code="server_error"))
                else:
                    self._json(500, {"error": {"type": "server_error", "message": str(e)}})
            except BadBody as e:
                if path == "/v1/responses":
                    self._json(e.status, responses_error_body(str(e)))
                else:
                    self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                if path == "/v1/responses":
                    self._json(400, responses_error_body(str(e)))
                elif path == "/v1/messages" and isinstance(e, ContextOverflow):
                    self._json(400, {"error": {"type": "invalid_request_error", "message": e.anthropic_text()}})
                else:
                    self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except StructuredOutputError as e:
                self._json(502, {"error": {"type": "structured_output_failed", "code": "structured_output_failed",
                                          "message": str(e)}})
            except ServerStarting as e:
                self._starting(e)
            except ServerPaused as e:                         # the pause's refusal carries Retry-After
                self._starting(e)
            except (QueueFull, QueueTimeout) as e:
                self._queue_refused(e)
            except (GpuBusy, EngineStarting, ModelUnavailable) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})
            except EngineDied as e:                          # before the answer started
                self._json(503, {"error": {"type": "server_error", "message": self._died(e)}})
            except EngineStuck as e:                         # the engine could not be ended
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})
            except ClientGone:                               # it left while queued
                pass
            finally:
                if getattr(svc._local, "svc", None) is not None:
                    svc.monitor.finish()
                self._end_turn()
                if self.watch_done is not None:
                    self.watch_done.set()
                if self.live is not None:
                    live_requests.close(self.live)
                    self.live = None
                if trace is not None:
                    trace.end()
                    self.trace = svc.request_ctx.trace = None

        def _props(self):
            name = parse_qs(urlsplit(self.path).query).get("model", [None])[0]
            target = router.shown() if name is None else router.service_for(name)
            if target is None:
                self._json(404, {"error": {"message": "model not found"}})
                return
            svc.bind(target)
            try:
                self._props_of()
            finally:
                svc.unbind()

        def _props_of(self):
            try:
                if not router.multi:
                    svc.wait_load()                          # a load in progress is waited for, not refused
            except (GpuBusy, EngineStuck, EngineDied) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                return
            if not svc.loaded() and not getattr(svc.engine, "unloaded", False):
                self._json(503, {"error": {"message": "the engine is not running"}})
                return
            names = {"repetition_penalty": "repeat_penalty", "penalty_last_n": "repeat_last_n"}
            params = {names.get(k, k): v for k, v in svc.sampling_defaults.items()
                      if k in ("temperature", "top_p", "top_k", "min_p", "seed", "repetition_penalty",
                               "presence_penalty", "frequency_penalty", "penalty_last_n")}
            params["n_predict"] = -1
            props = {"default_generation_settings": {"n_ctx": svc.engine.max_context, "params": params},
                     "total_slots": sum(r.slot_stats()["conversations"] for r in router.replicas_for(svc._local.svc)), "model_alias": svc.model, "chat_template": svc.template.source,
                     "modalities": {"vision": svc.vision is not None, "video": svc.video_on()},
                     "models_autoload": hasattr(svc.engine, "restart"),
                     "is_sleeping": not svc.loaded(), "chat_template_caps": {**svc.dialect.caps, **svc.effort_caps()}}
            side = svc.side_slot_info()
            if side is not None:                             # the technical session: one more slot, with a context of its own
                props["side_slot"] = side
                props["slot_contexts"] = [svc._slot_context(i) for i in range(svc.slot_stats()["total"])]
            if getattr(svc.engine, "model_path", None):
                props["model_path"] = svc.engine.model_path
            build = router.build()
            version = (build or {}).get("version") or getattr(svc.engine, "info", {}).get("version")
            if version:
                props["build_info"] = "basalt " + str(version)
            # "video" only where a video can be read: image input on, a model that reads video, FFmpeg found
            props["basalt"] = {"version": str(version) if version else None,
                               "capabilities": list(CAPABILITIES) + (["video"] if svc.video_on() else [])}
            self._json(200, props)

        def _control_local(self) -> bool:
            if settings.is_loopback(self.client_address[0]):
                return True
            self._json(403, {"error": {"type": "forbidden", "message": "the model can be controlled only from the PC the server runs on"}})
            return False

        def _control_secret(self) -> bool:
            """With --control-secret the control routes need the secret the server wrote to its data folder at start; the API key is not enough."""
            if not svc.control_token:
                return True
            if not key_matches(self.headers.get(CONTROL_HEADER, ""), svc.control_token):
                self._json(403, {"error": {"type": "forbidden", "message": f"the {CONTROL_HEADER} header is missing or wrong"}})
                return False
            return True

        def _key_given(self) -> bool:
            """The request carries this server's API key (no reply is written)."""
            auth = self.headers.get("Authorization", "")
            given = auth[7:].strip() if auth.lower().startswith("bearer ") else self.headers.get("x-api-key", "")
            return bool(svc.api_key) and key_matches(given, svc.api_key)

        def _page_may_change_things(self, navigation: bool) -> bool:
            """Whether this request may be given the cookie of the change secret: the page of the person on this PC, never agent-run code.
            With an API key the key is the proof; without one the request must be a browser's own navigation to the page, which a web
            page cannot forge and a program has to imitate."""
            if not svc.control_token or self.remote_listener or not settings.is_loopback(self.client_address[0]):
                return False
            if svc.api_key:
                if not self._key_given():
                    return False
            elif navigation:
                h = self.headers
                if (h.get("Sec-Fetch-Dest", ""), h.get("Sec-Fetch-Mode", "")) != ("document", "navigate") or h.get("Sec-Fetch-Site", "") not in ("none", "same-origin"):
                    return False
            else:
                return False
            return True

        def _control_cookie_header(self) -> str:
            return f"{self._control_cookie()}={svc.control_token}; Path=/; HttpOnly; SameSite=Strict"

        def _control_cookie(self) -> str:
            """One cookie name for each port: cookies are shared by every port of an address, and each server has its own secret."""
            return f"tadamoo_control_{self.server.server_address[1]}"

        def _write_secret(self) -> bool:
            """Whatever /api/* changes needs the server's secret, in the header (programs) or in the cookie the page got when it
            loaded: a program that merely reaches the port, or a page of another site, changes nothing. With no secret set (an
            embedded service) only the checks of each route apply."""
            token = svc.control_token
            if not token or self._via_key or self._via_voice:                           # a phone's own key is the stronger proof; the voice service's token opens only its routes
                return True
            if key_matches(self._secret_given(), token):
                return True
            if self._control_body():
                self._json(403, {"error": {"type": "forbidden", "code": "control_secret",
                                           "message": "this change needs the server's secret: reload the page (the server may have restarted)"}})
            return False

        def _secret_given(self) -> str:
            """The server's secret this request carries: in the header (programs) or in the cookie the page got."""
            given = self.headers.get(CONTROL_HEADER, "")
            if not given:
                try:
                    jar = SimpleCookie(self.headers.get("Cookie", ""))
                except CookieError:
                    jar = {}
                given = jar[self._control_cookie()].value if self._control_cookie() in jar else ""
            return given

        def _router_model_route(self) -> bool:
            """POST /models/load or /models/unload naming a model this server serves: the router's, not callAPIcall's
            voice route of the same path."""
            if request_path(self.path) not in ("/models/load", "/models/unload"):
                return False
            try:
                self._held_body = self._body(CONTROL_BODY_MAX) or b"{}"
                name = json.loads(self._held_body).get("model")
            except (BadBody, ValueError, AttributeError):
                return False
            return isinstance(name, str) and router.service_for(name) is not None

        def _own_page(self, what: str) -> bool:
            """A JSON body and no foreign Origin: the server's own page (or a program, which sends no Origin) may do it, another site's page may not."""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                self._discard_body()
                self._json(415, {"error": {"message": "send application/json"}})
                return False
            origin = (self.headers.get("Origin") or "").strip().rstrip("/")
            if origin:
                host = (self.headers.get("Host") or "").strip().lower()
                scheme, sep, rest = origin.lower().partition("://")
                same_host = bool(sep and host and scheme in ("http", "https") and rest == host)
                trusted = any(origin.lower() == str(t).strip().rstrip("/").lower() for t in (*getattr(svc, "allowed_origins", ()), *getattr(svc, "trusted_origins", ())))
                if not same_host and not trusted:
                    self._discard_body()
                    self._json(403, {"error": {"message": f"{what} only from the server's own page"}})
                    return False
            return True

        def _client_control(self) -> bool:
            """The model controls of the API (/load, /unload, /sleep, /wake, /v1/load, /v1/unload): from this PC, and with
            the control secret (header, or the page's cookie) when the server has one; a one-model server without a
            secret keeps loading and unloading for its page; to anyone else they do not exist (404)."""
            secret = bool(svc.control_token) and key_matches(self._secret_given(), svc.control_token)
            open_ = not svc.control_token and (getattr(router, "client_control", True) or request_path(self.path) in ("/sleep", "/wake"))
            if not (settings.is_loopback(self.client_address[0]) and (secret or open_)):
                self._discard_body()
                self._json(404, {"error": {"message": "not found"}})
                return False
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                self._discard_body()                         # a form post from a page cannot send JSON without asking first
                self._json(415, {"error": {"message": "send application/json"}})
                return False
            return True

        def _hosted_control(self, path: str) -> None:
            """POST /sleep, /wake and /v1/vram while Strata runs in place of Basalt-Plus's engine: its server does it and answers."""
            try:
                req = json_request(self._body(CONTROL_BODY_MAX) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                status, out = engine_host.HOST.ask(path, req if path == "/v1/vram" else {})
                self._json(status, out)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except engine_host.Refused as e:
                self._json(e.status, e.body)

        def _model_control(self, path: str) -> None:
            """POST /sleep and /wake (an outside owner takes or gives back the GPU), /v1/load and /v1/unload (one model,
            named or the one shown)."""
            try:
                raw = self._held_body if self._held_body is not None else self._body(CONTROL_BODY_MAX)
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path == "/pause":                             # refuse new requests at once; unload if asked
                    if req and set(req) != {"unload"}:
                        raise ValueError('send an empty JSON object, or {"unload": true|false}')
                    unload = req.get("unload", False)
                    if not isinstance(unload, bool):
                        raise ValueError("unload: true or false")
                    result = router.pause(unload)
                    self._json(200, {"status": "paused"} if result == "paused"
                                else {"status": "paused", "unload": result})
                    return
                if path in ("/sleep", "/wake"):
                    if req and set(req) != {"model"}:
                        raise ValueError('send an empty JSON object, or {"model": NAME}')
                    if req:                                     # one model, as idle-sleep: its next request wakes it
                        router.await_model(req["model"])
                        target = router.service_for(req["model"])
                        if target is None:
                            self._json(404, {"error": {"message": "model not found"}})
                            return
                        result = router.sleep_model(target, wake=path == "/wake")
                    else:                                       # every loaded model, held until POST /wake
                        result = router.sleep_control(wake=path == "/wake")
                    code = (200 if result in ("asleep", "awake") else 409 if result == "busy"
                            else 501 if result == "unsupported" else 503)
                    body = {"status": str(result)}
                    if getattr(result, "reason", None):                 # a refusal: its numbers, then why
                        body = {**result.fields, "status": str(result), "reason": result.reason}
                    self._json(code, body)
                    return
                if req.get("model") is not None:
                    router.await_model(req["model"])
                target = router.shown() if req.get("model") is None else router.service_for(req["model"])
                if target is None:
                    self._json(404, {"error": {"message": "model not found"}})
                    return
                svc.bind(target)
                if path in ("/v1/unload", "/models/unload"):
                    result = router.unload(target)
                    if result == "busy":
                        raise ModelBusy("a request is running or queued")
                elif target in router.pools or target.loading:                 # a load in progress: wait for it like any request
                    self._take_turn()
                    router.load(target)
                    result = "loaded"
                else:
                    self._take_turn()                # another model's turn: this load waits for it
                    if not target.fifo.acquire(blocking=False):
                        raise ModelBusy("a request is running or queued")
                    try:
                        with target.status_lock:
                            if target.status.get("busy") or target.status.get("queued"):
                                raise ModelBusy("a request is running or queued")
                        target.ensure_loaded()
                        target.last_request_at = time.time()
                    finally:
                        target.fifo.release()
                    result = "loaded"
                self._json(200, {"status": result, **target.v1_status()})
            except BadBody as e:
                if e.status == 413 and not self._chunked():
                    self._discard_body()             # an unread body makes Windows reset the connection before the answer
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except (ServerStarting, ServerPaused) as e:
                self._starting(e)
            except (GpuBusy, EngineStarting, ModelUnavailable) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})
            except EngineDied as e:
                self._json(503, {"error": {"type": "server_error", "message": self._died(e)}})
            except EngineStuck as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})
            except ClientGone:
                pass
            finally:
                self._end_turn()

        def _control_body(self) -> bool:
            """Read the unused body before replying so the client sees no TCP reset."""
            chunked = self._chunked()
            length = 0
            if not chunked:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._json(400, {"error": {"message": "invalid Content-Length"}})
                    return False
                if not 0 <= length <= CONTROL_BODY_MAX:
                    self._json(413, {"error": {"message": "control request body is limited to 64 KiB"}})
                    return False
            timeout = self.connection.gettimeout()
            try:
                self.connection.settimeout(2.0)
                if chunked:
                    self._read_chunked(CONTROL_BODY_MAX, keep=False)
                    complete = True
                else:
                    complete = len(self.rfile.read(length)) == length
            except BadBody as e:
                self._json(e.status, {"error": {"message": f"control request: {e}"}})
                return False
            except OSError:
                complete = False
            finally:
                self.connection.settimeout(timeout)
            if not complete:
                self._json(400, {"error": {"message": "incomplete control request body"}})
            return complete

        def _prefs(self) -> dict:
            """GET /api/prefs: the language (serve/lang.py) and the share of the RAM and of the commit limit every
            plan keeps free (loader.free_share: the Settings view's or the wizard's, else 15%)."""
            return {**lang_mod.info(),
                    "free_share": {"value": loader.free_share(), "default": loader.FREE_SHARE,
                                   "min": loader.FREE_SHARE_MIN, "max": loader.FREE_SHARE_MAX,
                                   "floor_bytes": loader.FREE_FLOOR},
                    "commit_counts_page_file_max": {"value": loader.counts_page_file_max(), "page_file_max_mib": hardware.page_file_max_mib()}}

        def _settings_get(self):
            """GET /api/settings: the config file's main fields, what the server runs with, and whether this client
            may change them (only from this PC, only with a --config file)."""
            info = getattr(svc, "settings_info", None) or {}
            path = info.get("config")
            out = {"config": path, "model": info.get("model"), "running": info.get("running") or {},
                   "from_command_line": info.get("cli") or [], "values": {}, "editable": False, "reason": "",
                   "fields": [f"{s}.{k}" for s, k in settings.FIELDS],
                   "limits": {"running_max": RUNNING_MAX, "spec_max": settings.SPEC_MAX, "kv": list(settings.KV_MODES),
                              "vision": list(VISION_MODES), "context_max": settings.CONTEXT_MAX,
                              "prefill_ceilings": list(settings.PREFILL_CEILINGS)},
                   "note": settings.RESTART_NOTE}
            if not path:
                out["reason"] = "The server was started without --config, so there is no settings file to save to."
            else:
                try:
                    out["values"] = settings.values_of(settings.read_file(path))
                except (OSError, ValueError) as e:
                    out["reason"] = f"Cannot read {path}: {getattr(e, 'strerror', None) or e}"
                else:
                    if not settings.is_loopback(self.client_address[0]):
                        out["reason"] = "Settings can be changed only from the PC the server runs on."
                    elif not os.access(path, os.W_OK):
                        out["reason"] = f"{path} is read-only."
                    else:
                        out["editable"] = True
            self._json(200, out)

        def _control_secret_file(self):
            """The --config file that holds the secret's switch and text, or None with the reply already sent."""
            path = (getattr(svc, "settings_info", None) or {}).get("config")
            if not path:
                self._json(409, {"error": {"type": "invalid_request_error", "message":
                                           "the server was started without --config: there is no settings file"}})
            return path

        def _control_secret_state(self, path):
            return {**settings.control_secret_state(path), "running": bool(svc.control_token), "note": settings.RESTART_NOTE}

        def _control_secret_get(self):
            """GET /api/control-secret: whether the secret is asked for, whether one is saved and whether this server runs with it; never the secret."""
            path = self._control_secret_file()
            if path:
                try:
                    self._json(200, self._control_secret_state(path))
                except (OSError, ValueError) as e:
                    self._json(500, {"error": {"type": "server_error", "message": f"cannot read {path}: {getattr(e, 'strerror', None) or e}"}})

        def _control_secret_post(self):
            """POST /api/control-secret {"enabled": bool, "secret": text | null}: save the switch and the chosen secret in the --config file (null removes the text).
            Only from this PC; it applies when the server starts again."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if not settings.is_loopback(self.client_address[0]):
                self._json(403, {"error": {"type": "forbidden", "message": "the secret can be changed only from the PC the server runs on"}})
                return
            try:
                req = json_request(raw or b"{}")
            except ValueError:
                req = None
            if not isinstance(req, dict) or not ({"enabled", "secret"} & set(req)):
                self._json(400, {"error": {"type": "invalid_request_error", "message": 'send {"enabled": true|false} and/or {"secret": "text" | null}'}})
                return
            path = self._control_secret_file()
            if not path:
                return
            changes = {}
            if "enabled" in req:
                if not isinstance(req["enabled"], bool):
                    self._json(400, {"error": {"type": "invalid_request_error", "message": "enabled is true or false"}})
                    return
                changes["server.control-secret"] = req["enabled"]
            if "secret" in req:
                changes["server.control-secret-value"] = req["secret"]
            try:
                result = settings.save(path, changes, settings.CONTROL_FIELDS)
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            except OSError as e:
                self._json(500, {"error": {"type": "server_error", "message": f"cannot write {path}: {e.strerror or e}"}})
                return
            print(f"[server] control secret settings saved to {path}: {', '.join(result['changed']) or 'nothing changed'}", flush=True)
            self._json(200, {"saved": True, "changed": result["changed"], **self._control_secret_state(path)})

        def _settings_post(self):
            """POST /api/settings {"changes": {"engine.spec": 7, "server.port": null, ...}}: validate and write them to
            the --config file. Only from this PC (the API key too, if set)."""
            try:                                            # read first: a refusal then reaches the client whole
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if not settings.is_loopback(self.client_address[0]):
                self._json(403, {"error": {"type": "forbidden",
                                           "message": "settings can be changed only from the PC the server runs on"}})
                return
            try:
                req = json_request(raw or b"{}")
            except ValueError:
                self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
                return
            path = (getattr(svc, "settings_info", None) or {}).get("config")
            if not path:
                self._json(409, {"error": {"type": "invalid_request_error", "message":
                                           "the server was started without --config: there is no settings file"}})
                return
            try:
                result = settings.save(path, req.get("changes") if isinstance(req, dict) else None)
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            except OSError as e:
                self._json(500, {"error": {"type": "server_error",
                                           "message": f"cannot write {path}: {e.strerror or e}"}})
                return
            print(f"[server] settings saved to {path}: {', '.join(result['changed']) or 'nothing changed'}"
                  f"{' (apply on restart)' if result['changed'] else ''}", flush=True)
            self._json(200, {"saved": True, **result, "note": settings.RESTART_NOTE})

        def _loader_post(self, what: str):
            """POST /api/loader/plan | load | calibrate, as JSON (and with the API key, if set).
            From any client; the server loads from its own disks. `autoload` (the Machine Default, voice functions first) is this PC's only."""
            try:                                            # read first: a refusal then reaches the client whole
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            parts = what.split("/")
            if len(parts) == 3 and parts[0] == "engines":
                self._engine_post(parts[1], parts[2], raw)
                return
            if what not in ("plan", "load", "calibrate", "length", "autoload"):
                self._json(404, {"error": {"message": "not found"}})
                return
            try:
                req = json_request(raw or b"{}")
            except ValueError:
                self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
                return
            try:
                if what == "plan":
                    model = (req or {}).get("model") if isinstance(req, dict) else None
                    self._json(200, loader_api.evaluate(svc, loader_api.clean((req or {}).get("values", {})),
                                                        model=model or None))
                elif what == "load":
                    engine_host.HOST.stop()                  # Basalt-Plus's engine takes the GPU back from another one
                    out = loader_api.load(svc, req)
                    self._json(200 if out.get("status") == "saved" else 202, out)
                elif what == "autoload":
                    if self.remote_listener or not settings.is_loopback(self.client_address[0]):
                        self._json(403, {"error": {"type": "forbidden", "message": "the automatic load is asked for only from the PC the server runs on"}})
                        return
                    engine_host.HOST.stop()
                    out = loader_api.autoload(svc)
                    self._json(200 if out.get("status") == "saved" else 202, out)
                elif what == "length":
                    action = (req or {}).get("action") if isinstance(req, dict) else None
                    if action != "set":
                        self._json(400, {"error": {"type": "invalid_request_error", "message": "action: set"}})
                    else:
                        try:
                            out = svc.lengths.set_manual(_whole(req.get("manual_limit_tokens")))
                        except (ValueError, AttributeError) as exc:
                            self._json(409 if not svc.loaded() else 400, {"error": {"type": "invalid_request_error", "message": str(exc) or "load the model first"}})
                        else:
                            self._json(200, {"length": out})
                else:
                    sup = loader_api.sup_of(svc)
                    if not svc.loaded() or svc.loading:
                        self._json(409, {"error": {"type": "invalid_request_error", "code": "not_loaded",
                                                   "message": "load the model first, then calibrate"}})
                    elif not sup.calibrate():
                        self._json(409, {"error": {"type": "model_busy", "code": "busy",
                                                   "message": "a load or a calibration is already running"}})
                    else:
                        self._json(202, {"status": "calibrating"})
            except loader_api.Refused as e:
                self._json(e.status, e.body)
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                self._json(500, {"error": {"type": "server_error", "message": f"cannot write the config file: {e}"}})

        def _engine_post(self, engine_id: str, action: str, raw: bytes):
            """POST /api/loader/engines/<id>/install | load | stop | source (serve/engine_host.py, engine_install.py)."""
            if engine_id not in engines.ENGINES:
                self._json(404, {"error": {"type": "invalid_request_error", "code": "unknown_engine", "message": "not found"}})
                return
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if action == "install":
                    self._json(*engines.install(engine_id, req.get("source") or None, bool(req.get("remember"))))
                elif action == "source":
                    self._json(200, {"sources": engine_install.set_source(engine_id, req.get("path") or None)})
                elif action == "stop":
                    self._json(200, engine_host.HOST.stop())
                elif action == "load":
                    out = engine_host.HOST.activate(svc, engine_id, engine_host.load_request(engine_id, req))
                    self._json(202, out)
                else:
                    self._json(404, {"error": {"message": "not found"}})
            except engine_host.Refused as e:
                self._json(e.status, e.body)
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})

        def _wizard_post(self, what: str):
            """POST /api/wizard/plan | measure | save (serve/loader_api.py), as JSON."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if what not in ("plan", "measure", "save"):
                self._json(404, {"error": {"message": "not found"}})
                return
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if what == "plan":
                    self._json(200, loader_api.wizard_plan(svc, req))
                elif what == "measure":
                    out = loader_api.wizard_measure(svc, req)
                    self._json(202, out)
                else:
                    self._json(200, loader_api.wizard_save(svc, req))
            except loader_api.Refused as e:
                self._json(e.status, e.body)
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                self._json(500, {"error": {"type": "server_error", "message": f"cannot write: {e}"}})

        def _cli_commands(self):
            """The slash commands for a terminal (serve/cli_commands.py): GET /api/agent/commands, POST /api/agent/sessions/<id>/cli-command."""
            from serve.cli_commands import CliCommands
            api = inference_api.InferenceApi(self._agent_sessions, self._plan_service, self._rag, lambda: _LLM.registry if _LLM is not None else llm.registry())

            def model():
                rows = model_list.openai_list(svc, True).get("data") or []
                return str(rows[0].get("id")) if rows else ""
            return CliCommands(self._agent_sessions, lambda: api, plans=lambda: self._plan_service().list(), model=model,
                               skills=lambda: [e for e in self._caps().overview().get("entries", []) if e.get("kind") == "skill" and e.get("state") != "off"],
                               personal=lambda: self._agent_sessions().skills.list(), wallet=lambda: self._wallet().overview(),
                               skills_route=lambda method, path, req: self._skills_api().route(method, path, req))

        def _inference(self, path, post=False):
            """GET /api/inference/profiles, GET|POST /api/inference/component/<kind>/<id> (serve/inference_api.py)."""
            api = inference_api.InferenceApi(self._agent_sessions, self._plan_service, self._rag, lambda: _LLM.registry if _LLM is not None else llm.registry())
            try:
                if path == "/api/inference/profiles":
                    return self._json(200, api.listing())
                parts = path[len("/api/inference/component/"):].split("/", 1)
                if len(parts) != 2 or not parts[1]:
                    return self._json(404, {"error": {"type": "invalid_request_error", "message": "not found"}})
                kind, ident = parts[0], urllib.parse.unquote(parts[1])
                if post:
                    req = json_request(self._body(1 << 20) or b"{}")
                    return self._json(200, api.put(kind, ident, req))
                return self._json(200, api.get(kind, ident))
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except inference_api.InferenceError as e:
                self._json(404 if e.code == "gone" else 400, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})
            except RunError as e:
                self._json(409 if e.code == "closed" else 400, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})

        def _mods(self, path, post=False):
            """GET /api/mods, POST /api/mods/<id>, GET|POST /api/mods/for/<kind>/<id> (serve/mods_api.py)."""
            from serve.mods_api import ModsApi
            from tadamoo.mods.registry import ModError
            api = ModsApi(_mods_registry(), self._agent_sessions, self._plan_service)
            try:
                rest = [unquote(p) for p in path[len("/api/mods"):].strip("/").split("/") if p]
                body = json_request(self._body(1 << 20) or b"{}") if post else None
                if not rest:
                    return self._json(200, api.listing())
                if rest == ["updates"]:
                    from tadamoo.mods import updates
                    if post:
                        return self._json(200, updates.run(_mods_registry(), fetch=True))
                    return self._json(200, {**updates.last(_mods_registry()), "due": updates.due(_mods_registry())})
                if rest == ["search"] and not post:
                    q = parse_qs(urlsplit(self.path).query)
                    return self._json(200, api.search((q.get("source") or [""])[0], (q.get("q") or [""])[0]))
                if rest == ["install"] and post:
                    return self._json(200, api.install(body))
                if len(rest) == 2 and rest[1] == "remove" and post:
                    return self._json(200, api.remove(rest[0], body))
                if len(rest) == 2 and rest[1] == "report" and not post:
                    return self._json(200, api.report(rest[0]))
                if rest[0] == "for" and len(rest) == 3:
                    return self._json(200, api.change(rest[1], rest[2], body) if post else api.component(rest[1], rest[2]))
                if len(rest) == 1 and post:
                    return self._json(200, api.toggle(rest[0], body))
                self._json(404, {"error": {"type": "invalid_request_error", "message": "not found"}})
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except (ModError, RunError) as e:
                self._json(400, {"error": {"type": "invalid_request_error", "code": getattr(e, "code", "bad_request"), "message": str(e)}})

        def _profiles_post(self):
            """POST /api/profiles {"action": "save"|"rename"|"delete"|"default"|"import" (load profiles only), "kind": "load"|"inference",
            ...}: as JSON (serve/profiles.py)."""
            try:
                req = json_request(self._body(1 << 20) or b"{}")
                out = profiles.change(req)
                if req.get("kind") == "inference" and _SESSIONS is not None:
                    _SESSIONS.profile_changed()                       # the conversations that follow a profile read it again
                self._json(200, out)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                self._json(500, {"error": {"type": "server_error", "message": f"cannot write the profiles: {e}"}})

        def _models_listing(self, rescan: bool = False) -> dict:
            """GET /api/models: the models folders, every model under them with its status, the running job."""
            path = (getattr(svc, "settings_info", None) or {}).get("config")
            try:
                current = settings.model_of(path) if path else None
            except (OSError, ValueError):
                current = None
            out = models.listing(rescan, current or (getattr(svc, "settings_info", None) or {}).get("model"))
            for m in out.get("models") or []:                    # the Download catalog's entry for a file it knows
                found = catalog.describe(m.get("path") or "")
                m["catalog"] = found["id"] if found else None
            out["editable"] = settings.is_loopback(self.client_address[0])
            return out

        def _bench_overview(self) -> dict:
            """GET /api/bench/overview: the models with what was measured for each, the published references, the metrics, and what the Model
            converter page needs to offer (the models to convert, the profiles and drafter layers that can be reused, the standard settings)."""
            listing = self._models_listing(False)
            ready = [m for m in listing.get("models") or [] if m.get("kind") == "basalt" and m.get("role") == "model" and m.get("status") == "ready"]
            out = modelbench.overview(ready)
            out["convertible"] = [{k: m.get(k) for k in ("id", "name", "quant", "path", "size_bytes", "experts_bytes", "mmproj", "vision", "mtp", "compat_bf16")}
                                  for m in listing.get("models") or [] if m.get("role") == "model" and m.get("status") == "convert"]
            out["profiles"] = [{"name": m.get("name"), "path": m.get("path")} for m in ready if not m.get("profile_plain")]
            out["tuned_packs"] = [{k: p[k] for k in ("id", "name", "quant")} for p in models.tuned_sources()]
            out["projectors"] = models.projector_files()
            out["standard"] = benchrun.standard_settings()
            out["power_w"] = benchrun.power_limit_w()
            out["job"] = benchrun.JOBS.status()
            out["editable"] = listing.get("editable")
            out["out_dir"] = listing.get("output_dir") or models.default_output_dir()
            return out

        def _bench_precheck(self, path: str, settings_: dict) -> None:
            """A test needs the GPU and the memory of its model: nothing else may hold them, and the Loader's own check must say it fits."""
            if models.JOBS.running():
                raise benchrun.Refused(409, {"error": {"type": "busy", "code": "busy", "message": "a conversion or a verification is running: wait for it to end"}})
            held = loader.engine_holds(svc.engine)
            if held["commit"] > (1 << 30):
                raise benchrun.Refused(409, {"error": {"type": "model_loaded", "code": "model_loaded",
                                                       "message": "a model is loaded and holds the GPU and the memory: unload it first (the test loads its own copy)"},
                                             "holds": held})
            facts = {**loader.model_facts(path), "projectors": models.projector_files()}
            values = {(f"server.{k}" if k in ("max-running", "vision", "vision-hold", "vision-projector", "media-cache") else f"engine.{k}"): v for k, v in settings_.items()}
            plan = loader.plan(values, facts, loader.system_now(getattr(svc, "gpu_index", 0)))
            if not plan["fits"]:
                raise benchrun.Refused(422, {"error": {"type": "insufficient_memory", "code": "does_not_fit",
                                                       "message": " ".join(loader.problem_text(x, "en") for x in plan["problems"])},
                                             "problems": [{**x, "text": loader.problem_text(x, "en"), "text_it": loader.problem_text(x, "it")} for x in plan["problems"]]})

        def _bench_post(self, what: str):
            """POST /api/bench/availability | run | cancel: only from this PC. A test that was already
            made under the same settings is not repeated without asking: `reuse` is "ask" (the default, answered 409), "reuse", "redo" or
            a choice for each step."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if what not in ("availability", "run", "cancel", "unload", "reload"):
                self._json(404, {"error": {"message": "not found"}})
                return
            if not settings.is_loopback(self.client_address[0]):
                self._json(403, {"error": {"type": "forbidden", "message": "models can be tested only from the PC the server runs on"}})
                return
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
            except ValueError:
                self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
                return
            try:
                if what == "cancel":
                    self._json(200, {"cancelled": benchrun.JOBS.cancel(), **benchrun.JOBS.status()})
                    return
                if what == "unload":                         # a test loads its own copy of the model: this one has to give the GPU and the memory back
                    r = svc.unload()
                    self._json(409 if r == "busy" else 200, {"status": r})
                    return
                if what == "reload":
                    try:
                        svc.load()
                        self._json(200, {"status": "loaded"})
                    except (GpuBusy, EngineDied, EngineStarting) as e:
                        self._json(503, {"error": {"type": "server_error", "message": str(e)}})
                    return
                path = str(req.get("path") or "")
                ready = [m for m in self._models_listing(False).get("models") or []
                         if m.get("kind") == "basalt" and m.get("status") == "ready" and models._norm(m.get("path") or "") == models._norm(path)]
                if not ready:
                    raise benchrun.Refused(404, {"error": {"type": "not_found", "message": "no such model among the ready ones"}})
                steps = [s for s in (req.get("steps") or modelbench.STEPS) if s in modelbench.STEPS]
                relax = [float(x) for x in (req.get("relax") or modelbench.RELAX_DEFAULT)]
                reps = max(1, min(5, int(req.get("reps") or 2)))
                n = max(10, min(500, int(req.get("n") or 200)))
                overrides = req.get("settings") if isinstance(req.get("settings"), dict) else None
                if what == "availability":
                    ident = modelbench.fingerprints(ready[0]["path"])
                    std = benchrun.standard_settings(overrides)
                    keyed = {**std, "relax": sorted({0.0, *relax}), "reps": reps, "power": benchrun.power_limit_w(), "n": n}
                    self._json(200, {"available": modelbench.availability(ident, keyed, steps), "settings": std})
                    return
                self._json(202, benchrun.JOBS.start(ready[0], steps, overrides, relax, reps, n, req.get("baseline") is not False, req.get("reuse") or "ask",
                                                    precheck=self._bench_precheck))
            except benchrun.Refused as e:
                self._json(e.status, e.body)
            except (ValueError, TypeError) as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})

        def _catalog(self) -> dict:
            """GET /api/models/catalog: the models the Download panel offers (serve/catalog.py); nothing secret, no network."""
            from tadamoo.edition import store
            return {"entries": [catalog.public(e) for e in catalog.CATALOG if not (e["uncensored"] and store())], "families": catalog.FAMILIES,
                    "licenses": catalog.LICENSES, "generic": catalog.GENERIC,
                    "uncensored_warning": catalog.UNCENSORED_WARNING, "reviewed": catalog.REVIEWED,
                    "dirs": models.dirs(), "default_dest": models.default_output_dir(),
                    "editable": settings.is_loopback(self.client_address[0])}

        def _hf_status(self) -> None:
            """GET /api/models/hf: where the Hugging Face token comes from and whose it is (asks Hugging Face)."""
            if not settings.is_loopback(self.client_address[0]):
                self._json(403, {"error": {"type": "forbidden", "message": "only from the PC the server runs on"}})
                return
            self._json(200, downloads.hf_status())

        def _models_post(self, what: str):
            """POST /api/models/dirs | plan | convert | verify | cancel | default | download-plan | download |
            download-cancel | hf-token: only from this PC (serve/models.py,
            serve/downloads.py). A conversion or a download needs the plan's token and confirm: true."""
            try:                                            # read first: a refusal then reaches the client whole
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
                return
            if what not in ("dirs", "plan", "convert", "verify", "cancel", "download-plan", "download",
                            "download-cancel", "hf-token", "origin"):
                self._json(404, {"error": {"message": "not found"}})
                return
            if not settings.is_loopback(self.client_address[0]):
                self._json(403, {"error": {"type": "forbidden",
                                           "message": "the models can be managed only from the PC the server runs on"}})
                return
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
            except ValueError:
                self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
                return
            try:
                if what == "dirs":
                    models.set_dirs(req.get("dirs"))
                    if getattr(svc, "model_catalog", None) is not None:
                        svc.model_catalog.invalidate()       # GET /v1/models scans the new folders
                    self._json(200, self._models_listing(True))
                elif what == "plan":
                    self._json(200, models.convert_plan(str(req.get("id") or ""), req.get("out_dir"), options=req.get("options")))
                elif what == "convert":
                    self._json(202, models.JOBS.start_convert(str(req.get("id") or ""), req.get("out_dir"),
                                                              req.get("token"), req.get("confirm"), options=req.get("options")))
                elif what == "verify":
                    self._json(202, models.JOBS.start_verify(req.get("path")))
                elif what == "origin":
                    self._json(200, {"path": req.get("path"), "origin": models.set_origin(req.get("path"), req.get("origin"))})
                elif what == "download-plan":
                    self._json(200, downloads.plan(str(req.get("id") or ""), req.get("dest")))
                elif what == "download":
                    self._json(202, downloads.DOWNLOADS.start(str(req.get("id") or ""), req.get("dest"),
                                                              req.get("token"), req.get("confirm"), req.get("ack")))
                elif what == "download-cancel":
                    self._json(200, {"cancelled": downloads.DOWNLOADS.cancel(), **downloads.DOWNLOADS.status()})
                elif what == "hf-token":
                    self._json(200, downloads.set_session_token(req.get("token")))
                else:
                    self._json(200, {"cancelled": models.JOBS.cancel(), **models.JOBS.status()})
            except models.DirsError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}, "fields": e.errors})
            except models.Refused as e:
                self._json(e.status, e.body)
            except downloads.DownloadError as e:
                self._json(502 if e.code in ("network", "gone") else 400,
                           {"error": {"type": "download_error", "code": e.code, "message": e.en, "message_it": e.it}})
            except OSError as e:
                self._json(500, {"error": {"type": "server_error", "message": f"{e.strerror or e}"}})

        def _chat_context(self):
            """POST /api/chat/context: the chat page's context meter and overflow policy (serve/chatctx.py)."""
            try:
                req = json_request(self._body() or b"{}")
                self._json(200, chatctx.fit(svc, req))
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except (GpuBusy, EngineStarting, EngineDied, EngineStuck) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})

        def _chat_abstract(self):
            """POST /api/chat/abstract {"text": a reply}: the short record of that reply the model reads in its place (serve/chatctx.py)."""
            try:
                req = json_request(self._body() or b"{}")
                text = req.get("text") if isinstance(req, dict) else None
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("text: the reply to abstract")
                limit = technical.limit(svc, "chat_abstract")
                if limit <= 0:
                    raise ValueError("the model is not loaded yet: its context is unknown")
                self._json(200, chatctx.abstract_reply(svc, text, limit, technical.counter(svc)))
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except (GpuBusy, EngineStarting, EngineDied, EngineStuck) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})

        def _summarize(self):
            """POST /api/summarize {"text", "level": integral|medium|high|executive, "language"?}: the text at that level of compression, written in the
            technical session (serve/summarylevels.py)."""
            from serve import summarylevels
            from tadamoo import digest
            try:
                req = json_request(self._body(summarylevels.MAX_TEXT_CHARS + 4096) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                language = req.get("language") or ""
                if not isinstance(language, str) or len(language) > 40:
                    raise ValueError("language: a language name")
                self._json(200, summarylevels.run(svc, req.get("text") if isinstance(req.get("text"), str) else "", req.get("level"), language.strip()))
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except digest.Stopped:
                self._json(409, {"error": {"type": "stopped", "message": "the summary was stopped"}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except (GpuBusy, EngineStarting, EngineDied, EngineStuck) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})

        def _chat_code_abstract(self):
            """POST /api/chat/code-abstract {"text": a message}: the message with each block of code replaced by a description, for the model only (serve/chatcode.py)."""
            from serve import chatcode
            try:
                req = json_request(self._body() or b"{}")
                text = req.get("text") if isinstance(req, dict) else None
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("text: the message with code")
                self._json(200, chatcode.abstract_message(svc, text, technical.limit(svc, "code_abstract"), technical.counter(svc)))
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ModelBusy as e:
                self._json(409, {"error": {"type": "model_busy", "message": str(e)}})
            except (GpuBusy, EngineStarting, EngineDied, EngineStuck) as e:
                self._json(503, {"error": {"type": "server_error", "message": str(e)}})

        def _logs(self):
            """GET /api/logs?after=<id>&limit=<n>: the newest lines after that id, and the newest id."""
            query = parse_qs(urlsplit(self.path).query)

            def number(name, default):
                try:
                    return max(0, int(query.get(name, [default])[0]))
                except ValueError:
                    return default
            after = number("after", None) if "after" in query else None
            limit = min(number("limit", LOG_FIRST_LINES), LOG_MAX_LINES) if after is None else \
                min(number("limit", LOG_MAX_LINES), LOG_MAX_LINES)
            lines, last = svc.logs.since(after or 0, limit)
            self._json(200, {"lines": lines, "last": last})

        def _reqlog(self):
            """GET /api/reqlog?after=<id>&max_chars=<n>: the request log's events after that id (serve/util/reqlog.py).
            With the log off the answer is 200 with "enabled": false and no events."""
            query = parse_qs(urlsplit(self.path).query)

            def number(name, default, high):
                try:
                    return min(high, max(0, int(query.get(name, [default])[0])))
                except ValueError:
                    return default
            after = number("after", 0, 1 << 62)
            self._json(200, svc.reqlog.since(after, max(1024, number("max_chars", 2 << 20, REQLOG_CHARS_MAX))))

        def _reqlog_export(self):
            """GET /api/reqlog/export?format=text|jsonl[&mask=secrets|personal][&hide=word,word]: everything the request log holds, as a downloaded
            file. Secrets are always hidden; `personal` also hides e-mail addresses, phone numbers, IBANs and tax codes, and `hide` lists words to hide."""
            query = parse_qs(urlsplit(self.path).query)
            fmt = query.get("format", ["text"])[0]
            if fmt not in ("text", "jsonl"):
                self._json(400, {"error": {"type": "invalid_request_error", "message": "format: text or jsonl"}})
                return
            level = query.get("mask", ["secrets"])[0]
            if level not in MASK_LEVELS:
                self._json(400, {"error": {"type": "invalid_request_error", "message": "mask: " + " or ".join(MASK_LEVELS)}})
                return
            mask = ExportMask(level, clean_words(query.get("hide", [""])[0]), known=[svc.api_key or "", os.environ.get("TADAMOO_API_KEY", "")],
                              vault_mask=Vault(userdata.path("vault")).mask)
            name = f"tadamoo-requests-{time.strftime('%Y%m%d-%H%M%S')}." + ("log" if fmt == "text" else "jsonl")
            self.send_response(200)
            self.send_header("Content-Type", ("text/plain" if fmt == "text" else "application/x-ndjson") + "; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()                                  # the length is not known: the connection ends it
            try:
                for piece in (export_text if fmt == "text" else export_jsonl)(svc.reqlog, mask):
                    self.wfile.write(piece.encode("utf-8"))
            except OSError:
                pass

        def _reqlog_clear(self):
            """POST /api/reqlog/clear: empty the request log."""
            if not self._control_body():
                return
            svc.reqlog.clear()
            self._json(200, {"cleared": True})

        # -- planner -----------------------------------------------------------------------------

        def _plan_service(self):
            return _plans_service(svc, self.server.server_address[1])

        def _no_web(self, path):
            """A server started with --no-web has no page: `/` says so (a 200, so a proxy's check of the root passes), the files of the page are not there."""
            if path == "":
                return self._json(200, {"service": "tadamoo", "web": False, "message": "This server serves its API only (--no-web).", "api": ["/v1", "/api", "/health"]})
            self._json(404, {"error": {"message": "not found"}})

        def _actions(self):
            """The list of what waits for the person, made from the live sources (conversations, plans, routines, the approvals board)."""
            global _ACTIONS
            if _ACTIONS is None:
                port = self.server.server_address[1]
                _ACTIONS = actions_mod.Actions(sessions=lambda: _SESSIONS, plans=lambda: _plans_service(svc, port) if _PLANS is not None else None,
                                               routines=lambda: _ROUTINES.scheduler if _ROUTINES is not None else None, approvals=_APPROVALS,
                                               path=userdata.path("actions_notified.json"), alerts=self._alert_board)
            return _ACTIONS

        def _alert_board(self):
            return alerts_mod.AlertBoard(userdata.path(alerts_mod.FILE))

        def _key_store(self):
            return server_key.KeyStore(userdata.path("server_key.json"))

        def _health_post(self):
            """POST /api/health/ingest {"source", "records": [{"kind", "at", "id"?, "data"}]}: the watch and Watch_ECG send what they measured and concluded; kept for the
            watch-health plugin (serve/health_store.py)."""
            try:
                raw = self._body(1 << 23)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            try:
                out = health_store.ingest(userdata.user_data_dir(), json_request(raw or b"{}"))
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                return self._json(500, {"error": {"type": "server_error", "message": f"cannot keep the records: {e.strerror or e}"}})
            self._json(200, out)

        def _server_key_post(self):
            """POST /api/server-key {"current", "new"}: the key in force is replaced and applied at once (serve/server_key.py)."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object {current, new}")
                holders = [_SESSIONS, _RUNNER]
                out = server_key.change(svc, self._key_store(), req.get("current"), req.get("new"), settings.is_loopback(self.client_address[0]) and not self.remote_listener, holders)
            except server_key.KeyChangeRefused as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                return self._json(500, {"error": {"type": "server_error", "message": f"cannot keep the key: {e.strerror or e}"}})
            print("[server] the API key was changed from a client and is in force now", flush=True)
            self._json(200, out)

        def _admin_restart_post(self):
            """POST /api/admin/restart {}: restarts the server, whether it is a plain process or a named service (serve/handler.py -> tadamoo/restart.py),
            and asks the voice service (if one is running) to restart too - a different process, started by the desktop app, not this one; it is a
            best-effort companion to the server restart, never a reason to fail it. Answers first, so the client has its confirmation before the
            server actually goes down."""
            try:
                self._body(settings.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            from tadamoo import restart as restart_mod
            voice_restarted = voice_service.restart()
            out = restart_mod.restart()
            out["voice_service_restarted"] = voice_restarted
            self._json(200, out)
            print(f"[server] restarting now ({out['way']}), asked from a client", flush=True)

        def _admin_engine(self, post: bool):
            """GET /api/admin/engine: whether Basalt (the engine) is on. POST /api/admin/engine {"on": true|false}: on makes the Loader's automatic load (the Machine Default,
            voice functions first), off ends the engine between requests (a busy one is not stopped). Any request for a model starts it again when it is off."""
            raw = b""
            if post:
                try:
                    raw = self._body(settings.BODY_MAX)
                except BadBody as e:
                    return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            if not post:
                return self._json(200, {"on": bool(svc.loaded() or engine_host.HOST.active()), "loading": bool(svc.loading), "standby": bool(getattr(svc, "standby", False))})
            try:
                req = json_request(raw or b"{}")
            except ValueError:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
            on = req.get("on") if isinstance(req, dict) else None
            if not isinstance(on, bool):
                return self._json(400, {"error": {"type": "invalid_request_error", "message": "on: true or false"}})
            try:
                if on:
                    if not settings.is_loopback(self.client_address[0]) or self.remote_listener:
                        return self._json(403, {"error": {"type": "forbidden", "message": "Basalt is turned on from the PC the server runs on"}})
                    if (svc.loaded() and not svc.loading) or engine_host.HOST.active():      # Strata is a loaded model too: it is not stopped to load another
                        return self._json(200, {"status": "loaded"})
                    engine_host.HOST.stop()
                    out = loader_api.autoload(svc)
                    return self._json(200 if out.get("status") == "saved" else 202, out)
                if engine_host.HOST.active():
                    engine_host.HOST.stop()
                    return self._json(200, {"status": "unloaded"})
                r = svc.unload()
                return self._json(409 if r == "busy" else 200, {"status": r})
            except loader_api.Refused as e:
                return self._json(e.status, e.body)
            except EngineStuck as e:
                return self._json(503, {"error": {"type": "server_error", "message": str(e)}})

        def _admin_voice_restart_post(self):
            """POST /api/admin/voice-service/restart {}: asks the voice service alone to restart, without touching this server. {"restarted": bool} -
            false when there was none running (nothing to do, not a failure)."""
            try:
                self._body(settings.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            self._json(200, {"restarted": voice_service.restart()})

        def _computer_post(self, path="/api/computer"):
            """POST /api/computer {"enabled", "monitor", "backend"} and POST /api/computer/install: this PC only (they let an agent act on the machine and download a program)."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            if not settings.is_loopback(self.client_address[0]) or self.remote_listener:
                return self._json(403, {"error": {"type": "forbidden", "message": "computer control is set only from the PC the server runs on"}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object {enabled, monitor, backend}")
                if path.rsplit("/", 1)[-1] == "install":
                    out = computer_api.install_program(ComputerPrefs(userdata.path("computer.json")))
                    print(f"[server] agent-desktop {out['installed']['version']} installed", flush=True)
                    return self._json(200, out)
                out = computer_api.save(ComputerPrefs(userdata.path("computer.json")), req)
            except computer_api.ComputerError as e:
                return self._json(502, {"error": {"type": "install_failed", "message": str(e)}})
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                return self._json(500, {"error": {"type": "server_error", "message": f"cannot keep the setting: {e.strerror or e}"}})
            print(f"[server] computer control {'on' if out['enabled'] else 'off'}, screen {out['monitor'] or 'all'}, backend {out['backend']}", flush=True)
            self._json(200, out)

        def _outbox_box(self, work):
            """The person's page of the Outbox and the agent's tools."""
            if self.engine_listener:
                return self._json(404, {"error": {"type": "not_found", "message": "not found"}})
            if not self._authorized():
                return None
            try:
                return self._json(200, work())
            except KeyError:
                return self._json(404, {"error": {"type": "not_found", "message": "no such message"}})
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})

        def _a2a_post(self, path):
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the agent settings can be changed only from the PC the server runs on"}})
            try:
                req = json_request(raw or b"{}")
                made = None
                if path == "/api/a2a":
                    a2a_api.save(req)
                elif path == "/api/a2a/keys":
                    made = a2a_api.create_key(req)
                elif path == "/api/a2a/keys/auth":
                    a2a_api.key_auth(req)
                elif path == "/api/a2a/sets":
                    a2a_api.save_set(req)
                elif path == "/api/a2a/sets/delete":
                    a2a_api.delete_set(req)
                else:
                    a2a_api.delete_key(req)
            except (a2a_api.A2ASettingsError, ValueError) as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                return self._json(500, {"error": {"type": "server_error", "message": f"cannot write the settings: {e.strerror or e}"}})
            self._json(200, {**a2a_api.view(self.headers.get("Host", ""), str(self.client_address[0])), **({"made": made} if made else {})})

        def _network_post(self, path):
            """POST /api/network | /api/network/test: this PC only (it writes the config file, and the test makes the server reach out)."""
            try:
                raw = self._body(settings.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            if not self._authorized():
                return
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the network settings can be changed only from the PC the server runs on"}})
            try:
                req = json_request(raw or b"{}")
                if path == "/api/network/test":
                    return self._json(200, network_api.test(svc, self.server.server_address[:2], req))
                result = network_api.save(svc, req)
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except OSError as e:
                return self._json(500, {"error": {"type": "server_error", "message": f"cannot write the config file: {e.strerror or e}"}})
            print(f"[server] network settings saved: {', '.join(result['changed']) or 'nothing changed'}{' (apply on restart)' if result['changed'] else ''}", flush=True)
            self._json(200, {**result, **network_api.view(svc, self.server.server_address[:2], True)})

        def _actions_post(self, path):
            try:
                req = json_request(self._body(1 << 16) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                acts = self._actions()
                if path == "/api/actions/notified":
                    return self._json(200, acts.mark_notified(req.get("ids"), str(req.get("channel") or "")))
                parts = path[len("/api/actions/"):].split("/")
                if len(parts) == 2 and parts[1] == "answer":
                    return self._json(200, acts.answer(unquote(parts[0]), req.get("value"), req.get("text")))
                self._json(404, {"error": {"message": "not found"}})
            except actions_mod.ActionError as exc:
                self._json(409 if exc.code == "gone" else 400, {"error": {"message": str(exc), "code": exc.code}})
            except (json.JSONDecodeError, BadBody, ValueError) as exc:
                self._json(400, {"error": {"message": str(exc)}})

        def _smarthome_post(self, path):
            try:
                req = json_request(self._body(1 << 20) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                directory = userdata.user_data_dir()
                if path == "/api/smarthome":
                    return self._json(200, smarthome_api.save(directory, req))
                if path == "/api/smarthome/camera-test":
                    return self._json(200, smarthome_api.camera_test(directory, req))
                if path == "/api/smarthome/switch":
                    return self._json(200, smarthome_api.switch(directory, req))
                if path == "/api/smarthome/watch":
                    action = req.get("action")
                    if action == "start":
                        smarthome_api.start(directory)
                    elif action == "stop":
                        smarthome_api.stop(directory)
                    else:
                        raise ValueError("action is start or stop")
                    return self._json(200, smarthome_api.overview(directory))
                row = self._alert_board().add(req.get("title"), req.get("text"), req.get("kind"), req.get("options"))
                return self._json(200, row)
            except (json.JSONDecodeError, BadBody, ValueError) as exc:
                self._json(400, {"error": {"message": str(exc)}})

        def _plan_skill(self, action, req):
            """POST /api/agent/plan-skill/propose | fill | chat | script: a plan that ended well, made into a personal skill (see tadamoo/personal_skills/from_plan.py)."""
            plan_id = req.get("plan_id")
            if not isinstance(plan_id, str) or not plan_id:
                return self._json(400, {"error": {"message": "send the plan_id"}})
            try:
                plan = self._plan_service().snapshot(plan_id)["plan"]
            except Exception as exc:
                return self._plan_error(exc)
            mgr = self._agent_sessions()
            if action == "propose":
                return self._json(200, mgr.plan_skill_propose(plan, plan_id))
            if action == "fill":
                return self._json(200, mgr.plan_skill_fill(plan, plan_id, req.get("nodes")))
            if action == "chat":
                return self._json(200, mgr.plan_skill_chat(plan, plan_id, req.get("params"), req.get("message")))
            return self._json(200, mgr.plan_skill_script(plan, plan_id, req.get("name"), req.get("description"), req.get("params"), req.get("approved")))

        def _plan_error(self, exc):
            if isinstance(exc, KeyError):
                self._json(404, {"error": {"message": f"not found: {exc.args[0] if exc.args else ''}"}})
            elif isinstance(exc, plans_mod.PlannerUnavailable):
                self._json(501, {"error": {"message": str(exc)}})
            elif isinstance(exc, BadBody):
                self._json(exc.status, {"error": {"message": str(exc)}})
            else:
                self._json(400, {"error": {"message": str(exc)}})

        def _agent_runner(self) -> AgentRunner:
            global _RUNNER
            if _RUNNER is None:
                _RUNNER = AgentRunner(userdata.path("journal"), f"http://127.0.0.1:{self.server.server_address[1]}",
                                      svc.api_key or "", boards=_board_for, board=_APPROVALS, persistence_file=userdata.path(persistence.FILE))
            return _RUNNER

        def _stores(self):
            from tadamoo.attachments import AttachmentStore, OutputStore
            return AttachmentStore(userdata.path("attachments")), OutputStore(userdata.path("outputs"))

        def _attachments_post(self, path):
            """Upload (the file as the request body) or remove an attached file. Only from this PC or a phone with a key."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "files can be attached only from the PC the server runs on"}})
            from tadamoo.attachments import MAX_STORED
            store, _ = self._stores()
            try:
                if path.rsplit("/", 1)[-1] == "remove":
                    _, _, session, att_id, _ = path.strip("/").split("/")
                    self._discard_body()
                    store.remove(session, att_id)
                    return self._json(200, {"removed": att_id})
                query = parse_qs(urlsplit(self.path).query)
                session, name = (query.get("session") or [""])[0], (query.get("name") or ["file"])[0]
                self._agent_sessions().get(session)                       # the conversation must exist
                if self._chunked():
                    self.close_connection = True
                    return self._json(411, {"error": {"message": "send the file with its length"}})
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    return self._json(411, {"error": {"message": "send the file with its length"}})
                if length <= 0:
                    return self._json(400, {"error": {"message": "the file is empty"}})
                if length > MAX_STORED:
                    self.close_connection = True
                    return self._json(413, {"error": {"message": f"the file is larger than {_size_text(MAX_STORED)}"}})
                tmp_dir = userdata.path("attachments") / ".incoming"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp = tmp_dir / ("up-" + secrets.token_hex(6))
                got = 0
                with tmp.open("wb") as f:
                    while got < length:
                        chunk = self.rfile.read(min(1 << 20, length - got))
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                if got != length:
                    tmp.unlink(missing_ok=True)
                    self.close_connection = True
                    return self._json(400, {"error": {"message": "the upload stopped before the end"}})
                meta = store.add(session, name, tmp)
                return self._json(200, {"attachment": meta})
            except RunError as e:
                return self._json(404, {"error": {"type": "agent", "message": str(e), "code": e.code}})
            except KeyError:
                return self._json(404, {"error": {"message": "That file is not there any more."}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _files_get(self, path):
            """The list of a conversation's files, a file itself (an image for preview), or a file the agent made (as a download)."""
            store, outputs = self._stores()
            try:
                parts = path.strip("/").split("/")                       # api, attachments|outputs, [session, id, [file]]
                kind = parts[1]
                if kind == "outputs" and len(parts) >= 4 and re.match(r"[a-f0-9]{12}:", parts[3]):      # a reference as a model writes it, with the name after the id
                    parts[3] = parts[3][:12]
                query = parse_qs(urlsplit(self.path).query)
                if len(parts) == 2:
                    session = (query.get("session") or [""])[0]
                    return self._json(200, {"items": (store if kind == "attachments" else outputs).list(session)})
                if kind == "attachments" and len(parts) == 5 and parts[4] == "file":
                    meta, file = store.get(parts[2], parts[3]), store.path(parts[2], parts[3])
                    types = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}
                    return self._send_file(file, types.get(meta["kind"], "application/octet-stream"), meta["name"], inline=meta["family"] == "image")
                if kind == "outputs" and len(parts) == 5 and parts[4] == "file":              # a picture the agent fetched, shown in the answer
                    meta, file = outputs.get(parts[2], parts[3])
                    shown = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}.get(file.suffix.lower().lstrip("."))
                    if shown is None:
                        raise KeyError(parts[3])
                    return self._send_file(file, shown, meta["name"], inline=True)
                if kind == "outputs" and len(parts) == 5 and parts[4] == "convert":            # a Markdown file the agent made, as Word, PDF ...
                    meta, file = outputs.get(parts[2], parts[3])
                    return self._send_converted(file, meta["name"], query)
                if kind == "outputs" and len(parts) == 4:
                    meta, file = outputs.get(parts[2], parts[3])
                    return self._send_file(file, "application/octet-stream", meta["name"], inline=False)
            except KeyError:
                return self._json(404, {"error": {"message": "That file is not there any more."}})
            self._json(404, {"error": {"message": "not found"}})

        def _send_converted(self, file, name, query):
            """A Markdown file as the person asked: only the converted one, or the Markdown and the converted one together in a zip."""
            if file.stat().st_size > mdexport.MAX_BYTES:
                return self._json(400, {"error": {"type": "export", "message": "That file is too large to convert."}})
            try:
                data, ctype, out_name = mdexport.prepare(file.read_bytes(), name, (query.get("mode") or ["converted"])[0], (query.get("format") or [""])[0],
                                                         (query.get("lang") or ["en"])[0])
            except ExportError as e:
                return self._json(400, {"error": {"type": "export", "message": str(e)}})
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition", export_api.disposition(out_name))
            self.send_header("X-Tadamoo-Filename", urllib.parse.quote(out_name, safe=""))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self._cors()
            self.end_headers()
            self.wfile.write(data)

        def _send_static_file(self, file, ctype):
            """A file of the browser's speech recognition: whole or a byte range of it (the loader asks for the first byte to learn that a file exists),
            cached for good (the revision of each file is pinned)."""
            size = file.stat().st_size
            start, end, status = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    start = max(size - int(m.group(2)), 0)
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self._cors()
            self.end_headers()
            left = end - start + 1
            with file.open("rb") as f:
                f.seek(start)
                while left > 0:
                    block = f.read(min(1 << 20, left))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)

        def _send_file(self, file, ctype, name, inline):
            size = file.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + urllib.parse.quote(name))
            self.send_header("Content-Security-Policy", "sandbox")          # what was attached never runs as a page
            self.send_header("Content-Length", str(size))
            self._cors()
            self.end_headers()
            with file.open("rb") as f:
                while True:
                    block = f.read(1 << 20)
                    if not block:
                        break
                    self.wfile.write(block)

        def _caps(self) -> CapabilityApi:
            global _CAPS
            with _CAPS_LOCK:                                  # the page's first requests come together: one index for all of them
                if _CAPS is None:
                    _CAPS = CapabilityApi(userdata.path("capabilities"), userdata.path("chat-workspace"))
            return _CAPS

        def _mcp_apps(self) -> AppsApi:
            global _APPS
            if _APPS is None:
                _APPS = AppsApi(lambda: self._caps().index.settings()["apps"])
            return _APPS

        def _mcp_apps_get(self, path):
            try:
                if path == "/api/mcp-apps/config":
                    return self._json(200, self._mcp_apps().config(self.server.server_address[0]))
                return self._json(200, self._mcp_apps().template(path[len("/api/mcp-apps/template/"):]))
            except AppsApiError as e:
                return self._json(404, {"error": {"type": "mcp_apps", "message": str(e)}})

        def _capabilities_get(self, path):
            try:
                api = self._caps()
                if path == "/api/capabilities/review":
                    return self._json(200, api.review((parse_qs(urlsplit(self.path).query).get("id") or [""])[0]))
                if path == "/api/capabilities/online":
                    return self._json(200, api.online())
                if path == "/api/capabilities/requests":
                    return self._json(200, api.requests())
                return self._json(200, api.overview())
            except CapabilityError as e:
                return self._json(404, {"error": {"type": "capabilities", "message": str(e), "code": e.code}})

        def _darkweb(self, path):
            """/api/darkweb: the dark web option's settings and its Tor, from this PC only."""
            from serve.darkweb_api import DarkwebApi, DarkwebError
            from tadamoo.darkweb_runtime import shared
            from tadamoo.edition import offered
            if not offered("darkweb"):
                self._discard_body()
                return self._json(404, {"error": {"type": "darkweb", "message": "not in this edition", "code": "edition"}})
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the dark web option can be set only from the PC the server runs on"}})
            api = DarkwebApi(shared())
            try:
                if self.command == "GET":
                    if path == "/api/darkweb/leaks":
                        return self._json(200, api.leaks())
                    if path == "/api/darkweb/custom":
                        return self._json(200, api.custom())
                    return self._json(200, api.get())
                try:
                    raw = self._body(1 << 14)
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                return self._json(200, api.post(path[len("/api/darkweb"):].strip("/"), req))
            except DarkwebError as e:
                return self._json(400 if e.code != "not_found" else 404, {"error": {"type": "darkweb", "message": str(e), "code": e.code}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _connectors_get(self, path):
            if not self._local_or_device():
                return self._json(403, {"error": {"type": "forbidden", "message": "connectors can be seen only from the PC the server runs on or a phone with a key"}})
            q = parse_qs(urlsplit(self.path).query)
            one = lambda name: (q.get(name) or [""])[0][:300]                                       # noqa: E731
            api = self._connectors_api()
            try:
                if path == "/api/connectors/providers":
                    return self._json(200, api.provider_rows())
                if path == "/api/connectors/settings":
                    return self._json(200, api.folder_settings())
                if path == "/api/connectors/config":
                    return self._json(200, api.config(one("id"), one("account")))
                if path == "/api/connectors/nvidia":
                    return self._json(200, api.nvidia_status())
                if path == "/api/connectors/github-token":
                    return self._json(200, api.github_token_status())
                if path == "/api/connectors/accounts":
                    return self._json(200, api.accounts(one("id")))
                if path == "/api/connectors/item":
                    return self._json(200, api.item(one("id")))
                return self._json(200, api.view(one("scope") or "all", one("kind"), one("state"), one("q")))
            except ConnectorError as e:
                return self._json(404 if e.code == "gone" else 400, {"error": {"type": "connectors", "message": str(e), "code": e.code}})

        def _connectors_api(self):
            def get(url):
                import time
                import urllib.request
                hit = _CONNECTOR_LISTS.get(url)
                if hit and time.time() - hit[0] < 600:                                  # a provider's list is asked again after ten minutes, not at every look
                    return hit[1]
                req = urllib.request.Request(url, headers={"User-Agent": "TaDaMoo-connectors", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=15) as r:                      # a list of names and descriptions: nothing is installed or run
                    body = r.read(2_000_000)
                _CONNECTOR_LISTS[url] = (time.time(), body)
                return body
            def reviewer():
                """The model that reads a connector before it is installed: the technical function, kept nowhere."""
                from tadamoo import llm
                from tadamoo.client import TadamooClient
                return llm.client_for("technical", TadamooClient(base_url=f"http://127.0.0.1:{self.server.server_address[1]}", api_key=svc.api_key or None))
            return ConnectorsApi(lambda: self._caps().overview()["entries"], lambda: (self._pskills().store.list(), ()), Providers(userdata.path("connectors") / "providers.json"), get, reviewer,
                                ConnectorInstaller(self._caps(), userdata.path("connectors"), userdata.path("vault")),
                                catalogue=lambda: catalogue_plugins(Path.home() / ".claude" / "plugins"))

        def _connectors_post(self, path="/api/connectors/providers"):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the providers can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path == "/api/connectors/review":
                    return self._json(200, self._connectors_api().review(str(req.get("id") or "")[:300]))
                if path == "/api/connectors/install":
                    return self._json(200, self._connectors_api().install(str(req.get("id") or "")[:300], req))
                if path == "/api/connectors/uninstall":
                    return self._json(200, self._connectors_api().uninstall(str(req.get("id") or "")[:300]))
                if path == "/api/connectors/configure":
                    return self._json(200, self._connectors_api().configure(str(req.get("id") or "")[:300], req.get("values"), str(req.get("account") or "")[:80],
                                                                            req.get("oauth_entry")))
                if path == "/api/connectors/accounts/add":
                    return self._json(200, self._connectors_api().add_account(str(req.get("id") or "")[:300], str(req.get("name") or "")[:80]))
                if path == "/api/connectors/accounts/remove":
                    return self._json(200, self._connectors_api().remove_account(str(req.get("id") or "")[:300], str(req.get("name") or "")[:80]))
                if path == "/api/connectors/accounts/default":
                    return self._json(200, self._connectors_api().set_default_account(str(req.get("id") or "")[:300], str(req.get("name") or "")[:80]))
                if path == "/api/connectors/configure/ask":
                    return self._json(200, self._connectors_api().configure_ask(str(req.get("id") or "")[:300], req.get("question"), req.get("history"), str(req.get("account") or "")[:80]))
                if path == "/api/connectors/update/plan":
                    return self._json(200, self._connectors_api().update_plan(str(req.get("id") or "")[:300], req.get("instructions"), req.get("language")))
                if path == "/api/connectors/update/apply":
                    return self._json(200, self._connectors_api().apply_update(req.get("token"), req.get("choice", "merge"), req.get("resolutions")))
                if path == "/api/connectors/updates":
                    return self._json(200, self._connectors_api().updates())
                if path == "/api/connectors/update":
                    return self._json(200, self._connectors_api().update(str(req.get("id") or "")[:300], req))
                if path == "/api/connectors/settings":
                    return self._json(200, self._connectors_api().folder_settings(req))
                if path == "/api/connectors/nvidia/install":
                    return self._json(200, self._connectors_api().nvidia_install())
                if path == "/api/connectors/github-token":
                    return self._json(200, self._connectors_api().set_github_token(req.get("token")))
                return self._json(200, self._connectors_api().change_providers(req))
            except ConnectorError as e:
                return self._json(400, {"error": {"type": "connectors", "message": str(e), "code": e.code}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _contacts_api(self) -> ContactsApi:
            return ContactsApi(ContactStore(userdata.path("contacts.json")))

        def _contacts_post(self, path):
            try:
                # base64 voice recordings (a few readings, a few seconds each) need far more room than the other, text-only actions.
                raw = self._body((1 << 22) if path == "/api/contacts/voice" else (1 << 15))
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api = self._contacts_api()
                if path == "/api/contacts/categories":
                    return self._json(200, api.change_categories(req))
                if path == "/api/contacts/types":
                    return self._json(200, api.change_types(req))
                if path == "/api/contacts/groups":
                    return self._json(200, api.change_groups(req))
                if path == "/api/contacts/voice":
                    return self._json(200, api.change_voice(req))
                return self._json(200, api.change_contacts(req))
            except ContactsError as e:
                return self._json(400, {"error": {"type": "contacts", "message": str(e), "code": e.code}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _capabilities_post(self, path):
            phone_may = path[len("/api/capabilities/"):] in ("settings", "requests/approve", "requests/reject")
            if not (settings.is_loopback(self.client_address[0]) or (phone_may and self._local_or_device())):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "capabilities can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            action = path[len("/api/capabilities/"):]
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api = self._caps()
                if action == "rescan":
                    return self._json(200, api.rescan())
                if action == "move":
                    return self._json(200, api.move(req.get("id"), req.get("node")))
                if action == "settings":
                    return self._json(200, api.settings(req))
                if action == "online":
                    return self._json(200, api.online_settings(req))
                if action == "remove":
                    return self._json(200, api.remove_installed(req.get("id")))
                if action == "requests/approve":
                    return self._json(200, api.approve_request(req.get("id"), req.get("number"), req))
                if action == "requests/reject":
                    return self._json(200, api.reject_request(req.get("id")))
            except CapabilityError as e:
                return self._json(409 if e.code == "gone" else 400, {"error": {"type": "capabilities", "message": str(e), "code": e.code}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _side_uses_view(self) -> dict:
            """The technical session and every use of it: the switch, the numbers, the prompt, the work counted so far and the jobs running."""
            stats = svc.side_stats_view() if hasattr(svc, "side_stats_view") else {}
            uses = side_uses.view()
            for row in uses:
                row["stats"] = stats.get(row["id"]) or {"calls": 0, "main": 0, "cut": 0, "cancelled": 0, "seconds": 0.0}
            route = self._technical_route()
            info = technical.session(svc, None, "executor")                                    # as a conversation of the agent meets it now
            used = next((p for p in route["providers"] if info and p["id"] == info["provider"]), None)
            return {"session": {"available": info is not None, "tokens": info["context"] if info else 0, "local": info is not None and not info["provider"],
                                "on_pc": bool(used and used["runs_here"]), "provider": used["name"] if used else ""},
                    "external": {"on": side_uses.external_on(), "window": side_uses.EXTERNAL_WINDOW}, "route": route, "master": side_uses.session_on(),
                    "uses": uses, "running": side_uses.running()}

        def _technical_route(self) -> dict:
            """Where the quick jobs run: this PC unless the person pointed the function `technical` at a provider, and the providers to choose from."""
            try:
                view = self._llm().overview()
            except Exception:
                return {"provider": "", "ok": True, "why": "", "providers": []}
            row = next((f for f in view["functions"] if f["id"] == "technical"), {})
            providers = [{"id": p["id"], "name": p.get("name") or p.get("label") or p.get("type") or p["id"], "model": p.get("model") or "",
                          "is_local": bool(p.get("is_local")), "this_server": bool(p.get("this_server")), "runs_here": bool(p.get("runs_here")),
                          "type": p.get("type") or "", "context_window": int(p.get("context_window") or 0)}
                         for p in view["providers"] if not p.get("agent_only") and not p.get("judge_only") and not p.get("speech_only")]
            return {"provider": row.get("provider") or "", "ok": bool(row.get("ok", True)), "why": row.get("why") or "", "providers": providers,
                    "forced": bool(row.get("forced")), "now": (row.get("now") or {}).get("provider") or ""}

        def _language_check_view(self) -> dict:
            """The list language -> model of the grammar check, the providers that may be chosen (the ones that run on this PC or its network) and the languages."""
            from serve import langcheck
            cfg = langcheck.read()
            providers = [p for p in self._technical_route()["providers"] if p["is_local"] or p["runs_here"]]
            names = {p["id"]: p["name"] for p in providers}
            return {"auto_offer": cfg["auto_offer"], "supported": langcheck.supported(), "providers": providers,
                    "languages": {c: {**row, "provider_name": names.get(row["provider"], ""), "ok": row["provider"] in names} for c, row in cfg["languages"].items()}}

        def _language_check_post(self, path):
            """POST /api/language-check (the list: from the PC the server runs on), /run {text, language} (the text corrected) and /offer {request} (the language to offer the check in)."""
            from serve import langcheck
            try:
                loopback = settings.is_loopback(self.client_address[0]) and not self.remote_listener
                req = json_request(self._body(langcheck.MAX_TEXT_CHARS * 4 + 4096) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path == "/api/language-check/offer":
                    request = req.get("request")
                    self._json(200, {"language": langcheck.offer(request if isinstance(request, str) else "")})
                elif path == "/api/language-check/run":
                    code = langcheck.language_of(req.get("language"))
                    self._json(200, langcheck.run(self._llm().registry, req.get("text") if isinstance(req.get("text"), str) else "", code))
                elif path == "/api/language-check":
                    if not loopback:
                        return self._json(403, {"error": {"type": "forbidden", "message": "this list can be changed only from the PC the server runs on"}})
                    if "set" in req:
                        row = req["set"] if isinstance(req["set"], dict) else {}
                        allowed = [p for p in self._technical_route()["providers"] if p["is_local"] or p["runs_here"]]
                        langcheck.set_language(langcheck.language_of(row.get("language")), row.get("provider"), row.get("model", ""), allowed)
                    elif "remove" in req:
                        langcheck.remove_language(langcheck.language_of(req["remove"]))
                    elif "auto_offer" in req:
                        langcheck.set_auto_offer(req["auto_offer"])
                    else:
                        raise ValueError("send set, remove or auto_offer")
                    self._json(200, self._language_check_view())
                else:
                    self._json(404, {"error": {"type": "not_found", "message": "no such route"}})
            except BadBody as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "message": str(e)}})
            except ValueError as e:                                              # includes langcheck.LangCheckError
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(e)}})

        def _side_uses_post(self):
            """Changing a use changes what the harness sends and where: only from the PC the server runs on."""
            if not settings.is_loopback(self.client_address[0]) or self.remote_listener:
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "this setting can be changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 16) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if "external" in req:
                    side_uses.set_external(req["external"])
                elif req.get("stop") is True:
                    side_uses.stop_all()
                elif "reset" in req:
                    side_uses.reset(None if req["reset"] == "all" else req["reset"])
                else:
                    side_uses.save(str(req.get("use") or ""), req.get("on"), req.get("params"), req.get("system"))
                self._json(200, self._side_uses_view())
            except BadBody as e:
                self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                self._json(400, {"error": {"message": str(e)}})

        def _billion_context_post(self):
            """The Billion Context setting changes what a conversation sends to the model: only from the PC the server runs on."""
            if not settings.is_loopback(self.client_address[0]) or self.remote_listener:
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "this setting can be changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 14) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                self._json(200, billion_context.set_enabled_port(req))
            except BadBody as e:
                self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                self._json(400, {"error": {"message": str(e)}})

        def _netwatch(self, path, post):
            """The security monitor: its exceptions can hide evidence, so it is shown and changed only on the PC the server runs on."""
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the security monitor is shown only on the PC the server runs on"}})
            try:
                if post:
                    try:
                        raw = self._body(1 << 16)
                    except BadBody as e:
                        return self._json(e.status, {"error": {"message": str(e)}})
                    req = json_request(raw or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    code, obj = netwatch_api.route_post(path, req)
                else:
                    query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                    code, obj = netwatch_api.route_get(path, query)
            except netwatch_api.NetwatchError as e:
                code, obj = netwatch_api.error_view(e)
            except (ValueError, TypeError) as e:
                code, obj = 400, {"error": {"message": str(e)}}
            self._json(code, obj)

        def _import_api(self):
            if _IMPORT is not None:
                return _IMPORT
            spaces = Spaces(userdata.path("capabilities"), userdata.path("planner") / "plans", userdata.path("personal-skills"))
            return import_api.ImportApi(Importer(spaces, plan_store=lambda: self._plan_service().store, on_plan_changed=lambda pid: self._plan_service().plan_changed(pid),
                                                 model=lambda: self._agent_sessions().model_client()),
                                        after=lambda kind: _CAPS.rescan() if _CAPS is not None else None)

        def _import(self, path, post):
            """Import, re-import and delete of skills, plugins, MCP servers and plans (serve/import_api.py). A path is a path on this PC, so only this PC may use it."""
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "things are imported only on the PC the server runs on"}})
            req: dict = {}
            if post:
                try:
                    req = json_request(self._body(1 << 16) or b"{}")
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                except ValueError:
                    return self._json(400, {"error": {"message": "send a JSON object"}})
                if not isinstance(req, dict):
                    return self._json(400, {"error": {"message": "send a JSON object"}})
            code, obj = self._import_api().route("POST" if post else "GET", path, req)
            self._json(code, obj)

        def _register_api(self):
            if _REGISTER is not None:
                return _REGISTER
            return register_api.RegisterApi(_task_folders, userdata.path("planner") / "plans", lambda row: self._agent_sessions().messenger.task_closed(row, "", "closed by the person"))

        def _register(self, path, post):
            """The register of open work (serve/register_api.py): it writes only the folders the person added, so any device with a key may use it."""
            req: dict = {}
            if post:
                try:
                    req = json_request(self._body(1 << 17) or b"{}")
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                except ValueError:
                    return self._json(400, {"error": {"message": "send a JSON object"}})
                if not isinstance(req, dict):
                    return self._json(400, {"error": {"message": "send a JSON object"}})
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            code, obj = self._register_api().route("POST" if post else "GET", path, query, req)
            self._json(code, obj)

        def _skills_api(self):
            if _SKILLS is not None:
                return _SKILLS
            imp = self._import_api().imp                                  # the importer the Imported tab uses, so a plan a plugin brings reaches the running planner
            return skills_api.SkillsApi(SkillManager(imp.spaces.cap_dir.parent, importer=imp, model=lambda: self._agent_sessions().model_client(), jobs=_SKILLS_JOBS,
                                                     on_change=lambda: _CAPS.rescan() if _CAPS is not None else None))

        def _skills(self, path, post):
            """Install, remove, turn on and off, update of skills (serve/skills_api.py). An address may be a folder of this PC and an installation runs programs on it, so only this PC may use it."""
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "skills are installed only on the PC the server runs on"}})
            req: dict = {}
            if post:
                try:
                    req = json_request(self._body(1 << 16) or b"{}")
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                except ValueError:
                    return self._json(400, {"error": {"message": "send a JSON object"}})
                if not isinstance(req, dict):
                    return self._json(400, {"error": {"message": "send a JSON object"}})
            code, obj = self._skills_api().route("POST" if post else "GET", path, req)
            self._json(code, obj)

        def _components(self, path, post):
            """The optional parts and their Install button: it runs installers on this PC, so only the PC the server runs on may use it."""
            from serve import components
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "parts are installed only from the PC the server runs on", "code": "remote"}})
            try:
                req = json_request(self._body(1 << 12) or b"{}") if post else {}
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})
            if not isinstance(req, dict):
                return self._json(400, {"error": {"message": "send a JSON object"}})
            return self._json(*components.route("POST" if post else "GET", path, req))

        def _installs(self, path, post):
            """The functions installed whole with one button (serve/installs.py): it runs installers on this PC, so only the PC the server runs on may use it."""
            from serve import installs
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "functions are installed only from the PC the server runs on", "code": "remote"}})
            try:
                req = json_request(self._body(1 << 14) or b"{}") if post else {}
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})
            if not isinstance(req, dict):
                return self._json(400, {"error": {"message": "send a JSON object"}})
            return self._json(*installs.route("POST" if post else "GET", path, req, installs.Context(rag=self._rag, websearch=self._websearch)))

        def _rea(self, path, post):
            """The REA switch and its installers: they start programs on this PC, so only the PC the server runs on may use them."""
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "reverse engineering is set up only on the PC the server runs on"}})
            try:
                if post:
                    try:
                        raw = self._body(1 << 16)
                    except BadBody as e:
                        return self._json(e.status, {"error": {"message": str(e)}})
                    req = json_request(raw or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    code, obj = rea_api.route_post(path, req)
                    if code == 200 and _CAPS is not None:
                        _CAPS.rescan()
                else:
                    code, obj = rea_api.route_get(path)
            except (ValueError, TypeError) as e:
                code, obj = 400, {"error": {"message": str(e)}}
            self._json(code, obj)

        def _llamacpp(self, path, post):
            """llama-server in the Loader: it starts a program and downloads files after a confirmation, so only the PC the server runs on may use it."""
            if not settings.is_loopback(self.client_address[0]) or self.remote_listener:
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "llama-server is managed only on the PC the server runs on"}})
            try:
                if post:
                    try:
                        raw = self._body(1 << 16)
                    except BadBody as e:
                        return self._json(e.status, {"error": {"message": str(e)}})
                    req = json_request(raw or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    code, obj = llamacpp_api.route_post(path, req)
                else:
                    code, obj = llamacpp_api.route_get(path)
            except (ValueError, TypeError) as e:
                code, obj = 400, {"error": {"message": str(e)}}
            self._json(code, obj)

        def _canary(self, path, post):
            """The exfiltration test: it starts a process and writes a config, so it is shown and changed only on the PC the server runs on."""
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the exfiltration test is shown only on the PC the server runs on"}})
            ctx = canary_api.Context(self.server.server_address[1], svc.api_key, svc.model if svc.loaded() else "")
            try:
                if post:
                    try:
                        raw = self._body(1 << 16)
                    except BadBody as e:
                        return self._json(e.status, {"error": {"message": str(e)}})
                    req = json_request(raw or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError("send a JSON object")
                    code, obj = canary_api.route_post(path, req, ctx)
                else:
                    query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                    code, obj = canary_api.route_get(path, query, ctx)
            except canary_api.CanaryError as e:
                code, obj = canary_api.error_view(e)
            except (ValueError, TypeError) as e:
                code, obj = 400, {"error": {"message": str(e)}}
            self._json(code, obj)

        def _canary_gui(self, method):
            """The Openweight Canary page (results by level, conversations, catalogs, settings, run): shown only on the PC the server runs on.
            The page itself needs no key; its API does."""
            post = method == "POST"
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the Canary page is shown only on the PC the server runs on"}})
            where = urlsplit(self.path).path
            if where == "/canary":
                self.send_response(308)
                self.send_header("Location", "/canary/" + ("?" + urlsplit(self.path).query if urlsplit(self.path).query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if where != "/canary/" and not self._authorized():
                if post:
                    self._discard_body()
                return
            body = b""
            if post:
                try:
                    body = self._body(1 << 20)
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
            ctx = canary_api.Context(self.server.server_address[1], svc.api_key, svc.model if svc.loaded() else "")
            try:
                code, data, ctype, extra = canary_api.gui_response(method, self.path, self.headers, body, ctx)
            except canary_api.CanaryError as e:
                code, obj = canary_api.error_view(e)
                return self._json(code, obj)
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _knowledge_post(self, path):
            """The settings of the project notes, the wiki and the reference documents: only from this PC and the page itself."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "these settings can be changed only from this PC or a paired device"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            prefs = KnowledgePrefs(userdata.path("knowledge.json"))
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path.endswith("wiki-check"):
                    return self._json(200, check_wiki(clean_url(req.get("wiki_url", prefs.read()["wiki_url"]))))
                prefs.write(req)
                return self._json(200, prefs.view())
            except KnowledgeError as e:
                return self._json(400, {"error": {"type": "knowledge", "message": str(e), "field": e.field}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _intake_post(self):
            """The settings of the look at a request, the questions and the suggestions: only from this PC and the page itself."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "these settings can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 12)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            prefs = IntakePrefs(userdata.path("intake.json"))
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if req.get("optimize_prompt") is True and technical.session(svc, None, "executor") is None:
                    raise IntakeError("Optimize prompt needs the technical session: turn it on in Loader > Technical session, then load the model.", "optimize_prompt")
                prefs.write(req)
                if "intake" in req and _SESSIONS is not None:
                    _SESSIONS.update_intake(prefs.read()["intake"])
                if "optimize_prompt" in req and _SESSIONS is not None:
                    _SESSIONS.update_optimize(prefs.read()["optimize_prompt"])
                return self._json(200, prefs.view())
            except IntakeError as e:
                return self._json(400, {"error": {"type": "intake", "message": str(e), "field": e.field}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _gate_post(self):
            """The settings of the verify gate and the turn's end: only from this PC and the page itself, since the commands run on this PC."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "these settings can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            prefs = GatePrefs(userdata.path("gate.json"))
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                prefs.write(req)
                return self._json(200, prefs.view())
            except GateError as e:
                return self._json(400, {"error": {"type": "gate", "message": str(e), "field": e.field}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _terminal_post(self):
            """The settings of the command line: only from this PC and the page itself, since they hold the key the module sends to a server."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "these settings can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            prefs = TerminalPrefs(userdata.path("terminal.json"))
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                prefs.write(req)
                return self._json(200, prefs.view())
            except TerminalError as e:
                return self._json(400, {"error": {"type": "terminal", "message": str(e), "field": e.field}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _coding_get(self):
            """The checks a folder suggests and what the person accepted for it; only this PC, since accepting lets commands run here."""
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the project checks are shown only on the PC the server runs on"}})
            asked = (parse_qs(urlsplit(self.path).query).get("workspace") or [""])[0]
            if not asked:
                return self._json(200, {"roles": list(ROLE_IDS), "coding_role": CODING_ROLE})
            try:
                folder = AgentRunner.check_workspace(asked)
                return self._json(200, {**CodingPrefs(userdata.path("coding.json")).view(folder), "verify_gate": GatePrefs(userdata.path("gate.json")).read()["verify_gate"]})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e), "code": getattr(e, "code", "")}})

        def _coding_post(self):
            """Saves what the person accepted for a folder, and tells the conversations running in it."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the project checks can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 15)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                folder = AgentRunner.check_workspace(req.get("workspace"))
                view = CodingPrefs(userdata.path("coding.json")).accept(folder, req.get("accepted"), req.get("own"))
                told = self._agent_sessions().update_checks(folder)
                return self._json(200, {**view, "told": told, "verify_gate": GatePrefs(userdata.path("gate.json")).read()["verify_gate"]})
            except CodingError as e:
                return self._json(400, {"error": {"type": "coding", "message": str(e), "field": e.field}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e), "code": getattr(e, "code", "")}})

        def _mcp_auth(self) -> McpAuthApi:
            global _MCP_AUTH
            caps = self._caps()
            with _MCP_AUTH_LOCK:                              # one sign-in service, so a sign-in started by one request is found by the browser's return
                if _MCP_AUTH is None:
                    from tadamoo.llm.credentials import default_store
                    from tadamoo.mcp_oauth import OAuthStore
                    port = self.server.server_address[1]
                    _MCP_AUTH = McpAuthApi(caps, OAuthStore(userdata.path("mcp_oauth.json"), default_store(userdata.user_data_dir())),
                                           lambda: f"http://127.0.0.1:{port}/api/mcp/auth/callback", vault=lambda: Vault(userdata.path("vault")))
            return _MCP_AUTH

        def _app_connect(self, post):
            """The apps connected with one button (serve/app_connect.py): GET says which are, POST {id, client_id?, client_secret?} connects one. Only from this PC."""
            from serve import app_connect
            if not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "signing in is done only from the PC the server runs on"}})

            def add(name, url):
                code, obj = self._import_api().route("POST", "/api/import/mcp/import", {"path": url, "server": name})
                if code != 200:
                    raise app_connect.ConnectError(str((obj.get("error") or {}).get("message") or f"HTTP {code}"), "not_added")
            try:
                apps = app_connect.AppConnect(self._mcp_auth(), add)
                if not post:
                    return self._json(200, {"apps": apps.view()})
                req = json_request(self._body(1 << 14) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                return self._json(200, apps.connect(req.get("id"), req.get("client_id"), req.get("client_secret")))
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except ValueError as e:                                # ConnectError and McpAuthError are ValueErrors with a code
                return self._json(400, {"error": {"message": str(e), "code": getattr(e, "code", "")}})

        def _mcp_callback(self):
            """The browser comes back from the authorization server with a code. Only this PC; the `state` says which sign-in it is."""
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "signing in is done only from the PC the server runs on"}})
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            ok, message = self._mcp_auth().callback(query)
            body = result_page(ok, message)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def _voice_error(self, e: Exception):
            if isinstance(e, voice_settings.VoiceSettingsError):
                return self._json(400, {"error": e.body()})
            if isinstance(e, models.Refused):
                return self._json(e.status, e.body)
            if isinstance(e, downloads.DownloadError):
                return self._json(502 if e.code in ("network", "gone") else 400,
                                  {"error": {"type": "download_error", "code": e.code, "message": e.en, "message_it": e.it}})
            return self._json(500, {"error": {"type": "server_error", "message": f"{getattr(e, 'strerror', None) or e}"}})

        def _voice_get(self, path, query):
            try:
                if path == "/api/voice/models":
                    return self._json(200, voice_api.overview())
                if path == "/api/voice/download/status":
                    return self._json(200, voice_api.status())
                if path == "/api/voice/service":
                    voice_service.ensure_token()
                    return self._json(200, voice_service.status())
                if path == "/api/voice/functions":
                    return self._json(200, voice_loader.info(svc))
                if path == "/api/voice/brain":
                    return self._json(200, voice_api.brain_view())
                if path == "/api/voice/telephony":
                    return self._json(200, voice_api.telephony_view())
                if path == "/api/voice/meetings":
                    return self._json(200, voice_settings.meetings())
                if path == "/api/voice/interruptions":
                    return self._json(200, voice_settings.interruptions())
                if path == "/api/voice/language":
                    return self._json(200, voice_settings.language())
                if path == "/api/voice/calls":
                    return self._json(200, voice_calls.calls())
                if path == "/api/voice/connector":
                    return self._json(200, voice_connector.info())
                if path == "/api/voice/dictation":
                    return self._json(200, voice_settings.dictation())
                if path == "/api/voice/stt-clients":
                    return self._json(200, voice_settings.stt_clients())
                if path == "/api/voice/engines":
                    return self._json(200, voice_engines_jobs.info())
                if path == "/api/voice/learn":
                    return self._json(200, learn_manager.info())
                if path == "/api/voice/custom-words":
                    return self._json(200, voice_settings.custom_words())
                if path == "/api/voice/zonos3":
                    return self._json(200, voice_settings.zonos3())
                if path == "/api/voice/clone-engine":
                    return self._json(200, voice_settings.clone_engine())
                if path == "/api/voice/speech-params":
                    return self._json(200, voice_settings.speech_params())
                if path == "/api/voice/wake":
                    return self._json(200, voice_settings.wake())
                return self._json(200, voice_api.plan((query.get("id") or [""])[0]))
            except (voice_settings.VoiceSettingsError, models.Refused, downloads.DownloadError, OSError) as e:
                return self._voice_error(e)

        def _voice_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the voice models are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
            except ValueError:
                return self._json(400, {"error": {"type": "invalid_request_error", "message": "the body is not valid JSON"}})
            routes = {"/api/voice/select": voice_api.select, "/api/voice/placement": voice_api.placement,
                      "/api/voice/models-dir": voice_api.set_models_dir, "/api/voice/download": voice_api.download,
                      "/api/voice/engines/install": voice_engines_jobs.install, "/api/voice/engines/cancel": voice_engines_jobs.cancel,
                      "/api/voice/learn/start": learn_manager.start, "/api/voice/learn/stop": learn_manager.stop, "/api/voice/learn/pause": learn_manager.pause,
                      "/api/voice/learn/resume": learn_manager.resume, "/api/voice/learn/elevate": learn_manager.elevate, "/api/voice/learn/narrate": learn_manager.narrate, "/api/voice/learn/draft": learn_manager.draft, "/api/voice/learn/draft/edit": learn_manager.draft_edit, "/api/voice/learn/draft/answer": learn_manager.draft_answer, "/api/voice/learn/draft/publish": learn_manager.publish, "/api/voice/learn/frame": learn_manager.frame, "/api/voice/learn/mark": learn_manager.mark,
                      "/api/voice/download/cancel": lambda _req: voice_api.cancel(), "/api/voice/enabled": voice_api.set_enabled, "/api/voice/load-mode": voice_api.set_load_mode, "/api/voice/brain": voice_api.set_brain, "/api/voice/telephony": voice_api.set_telephony, "/api/voice/meetings": voice_settings.set_meetings, "/api/voice/interruptions": voice_settings.set_interruptions, "/api/voice/language": voice_settings.set_language, "/api/voice/calls": voice_calls.set_calls, "/api/voice/dictation": voice_settings.set_dictation, "/api/voice/stt-clients": voice_settings.set_stt_clients, "/api/voice/custom-words": voice_settings.set_custom_words, "/api/voice/zonos3": voice_settings.set_zonos3, "/api/voice/clone-engine": voice_settings.set_clone_engine, "/api/voice/speech-params": voice_settings.set_speech_params, "/api/voice/wake": voice_api.set_wake,
                      "/api/voice/functions/plan": lambda r: voice_loader.plan(svc, r.get("desired"), only=r.get("only")),
                      "/api/voice/functions/apply": lambda r: voice_loader.apply(svc, r),
                      "/api/voice/functions/stop": lambda r: voice_loader.stop(svc, r),
                      "/api/voice/functions/reload-llm": lambda r: voice_loader.reload_llm(svc, r)}
            if path == "/api/voice/service/call":                 # the Voice tab's request to the voice service, from the list in voice_proxy
                status, out = voice_api.service_call(req)
                return self._json(status, out)
            if path == "/api/voice/connector/install":            # opens Zadig for the dongle the person chose (serve/voice_connector.py)
                status, out = voice_connector.install(req)
                return self._json(status, out)
            if path not in routes:
                return self._json(404, {"error": {"message": "not found"}})
            try:
                out = routes[path](req)
                self._json(202 if path in ("/api/voice/download", "/api/voice/functions/reload-llm") or out.get("status") == "started" else 200, out)
            except learn_manager.LearnError as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})
            except voice_engines_jobs.Refused as e:
                self._json(e.status, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})
            except (voice_settings.VoiceSettingsError, models.Refused, downloads.DownloadError, OSError) as e:
                self._voice_error(e)

        def _telegram(self) -> TelegramService:
            return telegram_service(lambda: self._agent_sessions())

        def _permission_level(self, post: bool) -> None:
            """GET /api/permission-level (every channel, or `?channel=`) and POST {channel, level}. This PC only."""
            if self.remote_listener or not settings.is_loopback(self.client_address[0]):
                if post:
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "code": "forbidden", "message": "the permission levels are shown and changed only on the PC the server runs on"}})
            store = permission_levels()
            try:
                if not post:
                    channel = (parse_qs(urlsplit(self.path).query).get("channel") or [None])[0]
                    if channel is None:
                        return self._json(200, store.overview())
                    permission_level.check_channel(channel)
                    return self._json(200, {"channel": channel, "level": store.get(channel), "set": store.is_set(channel)})
                req = json_request(self._body(1 << 12) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                level = store.set(req.get("channel"), req.get("level"))
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except PermissionLevelError as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "code": e.code, "message": str(e)}})
            except ValueError as e:
                return self._json(400, {"error": {"type": "invalid_request_error", "code": "bad_body", "message": str(e)}})
            channel = req["channel"]
            if _SESSIONS is not None and channel != "chat":             # the Chat's conversations take a lowered level at their next turn
                _SESSIONS.hold_channel(channel, level, _TELEGRAM.own_sessions() if channel == "telegram" and _TELEGRAM is not None else ())
            print(f"[server] permission level of {channel}: {level}", file=sys.stderr, flush=True)
            self._json(200, {**store.overview(), "channel": channel, "level": level})

        def _channel(self) -> "str | None":
            """The channel an agent request comes from: the voice service by its token, the Chat otherwise; None for a phone, which has its own limits."""
            if self._via_voice:
                return "voice"
            return None if self.remote_listener else "chat"

        def _telegram_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the Telegram settings are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api, action = self._telegram(), path[len("/api/telegram/"):]
                routes = {"settings": lambda: api.set_settings(req), "token": lambda: api.set_token(req.get("token")), "allow": lambda: api.allow(req),
                          "pairing": lambda: api.pairing(req), "import": api.import_hermes, "test": api.test, "send-test": lambda: api.send_test(req.get("text")),
                          "send": lambda: api.send(req.get("text"))}                       # the agent's `telegram_send`: to the person's own chat only
                if action not in routes:
                    return self._json(404, {"error": {"message": "not found"}})
                return self._json(200, routes[action]())
            except TelegramServiceError as e:
                return self._json(e.status, {"error": {"type": "telegram", "code": e.code, "message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "telegram", "message": str(e)}})

        def _websearch(self) -> WebSearchApi:
            global _WEBSEARCH
            if _WEBSEARCH is None:
                _WEBSEARCH = WebSearchApi()
            return _WEBSEARCH

        def _websearch_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the web search settings are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 14)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api, action = self._websearch(), path[len("/api/websearch/"):]
                if action == "select":
                    return self._json(200, api.select(req))
                if action == "key":
                    return self._json(200, api.set_key(req.get("provider"), req.get("key")))
                if action == "test":
                    return self._json(200, api.test(req.get("provider")))
                if action == "install":
                    return self._json(200, api.install(req.get("provider")))
                if action == "stop":
                    return self._json(200, api.stop(req.get("provider")))
                if action == "uninstall":
                    return self._json(200, api.uninstall(req.get("provider")))
                if action == "custom/add":
                    return self._json(200, api.custom_add(req.get("kind"), req.get("name"), req.get("url")))
                if action == "custom/toggle":
                    return self._json(200, api.custom_toggle(req.get("kind"), req.get("name"), req.get("enabled")))
                if action == "custom/remove":
                    return self._json(200, api.custom_remove(req.get("kind"), req.get("name")))
                return self._json(404, {"error": {"message": "not found"}})
            except WebSearchError as e:
                return self._json(400, {"error": {"type": "websearch", "code": e.code, "message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "websearch", "message": str(e)}})

        def _personas(self) -> PersonasApi:
            global _PERSONAS
            if _PERSONAS is None:
                _PERSONAS = PersonasApi(PersonaStore(userdata.path("personas"), key_dir=userdata.path("vault")))
                _PERSONAS.learning = self._persona_learning()
            return _PERSONAS

        def _persona_learning(self) -> PersonaLearningWorker:
            """Writes what a personality learns from its conversations, in the background; the conversations tell it when a turn ends."""
            global _PERSONA_LEARNING
            if _PERSONA_LEARNING is None:
                from tadamoo.client import TadamooClient
                from tadamoo.llm import client_for
                endpoint = f"http://127.0.0.1:{self.server.server_address[1]}"
                worker = PersonaLearningWorker(self._personas().store, lambda: client_for("memory", TadamooClient(base_url=endpoint, api_key=svc.api_key or None)),
                                               lambda: gpu_free(svc, mine=worker.last))
                _PERSONA_LEARNING = worker
                worker.start()
            return _PERSONA_LEARNING

        def _rag_store(self) -> RagStore:
            global _RAG
            if _RAG is None:
                _RAG = RagStore(userdata.path("rag"), embedder=self._rag_embed().provider, forbidden=[userdata.user_data_dir()], password=vault_password(userdata.path("vault")))
            return _RAG

        def _rag_embed(self):
            global _RAG_EMBED
            if _RAG_EMBED is None:
                from tadamoo.rag.embed_client import EmbedService
                from tadamoo.rag.settings import RagSettings
                port, settings_file = self.server.server_address[1], RagSettings(userdata.path("rag"))
                from tadamoo.rag.embed_client import basalt_exe
                _RAG_EMBED = EmbedService(settings_file.read, models.dirs, lambda: f"http://127.0.0.1:{port}",
                                          engine_exe=lambda: basalt_exe(loader_api.engine_bin_of(svc) or ""))
            return _RAG_EMBED

        def _rag_sync(self):
            """The refresh of the archives, one for the server: it holds the one-run-per-archive guard and the pause between requests to a site. An update waits while a
            heavy job has the local model out (docs/heavy-swap.md); the company wiki's address is the one of Settings > Memories > Wiki unless a source names its own."""
            global _RAG_SYNC
            if _RAG_SYNC is None:
                from tadamoo.integrations.wikibridge_client import WikiBridgeClient
                from tadamoo.rag.sources.engine import Sync
                from tadamoo import llm
                prefs = KnowledgePrefs(userdata.path("knowledge.json"))
                _RAG_SYNC = Sync(self._rag_store(), wiki_client=lambda address: WikiBridgeClient.from_environment(url=address or prefs.read()["wiki_url"] or None, timeout=20.0),
                                 busy=lambda: "a heavy job has the local model out" if llm.registry().swap() is not None else "")
            return _RAG_SYNC

        def _rag(self) -> RagApi:
            chat = userdata.path("chat-workspace")
            global _RAG_JOBS
            if _RAG_JOBS is None:
                _RAG_JOBS = RagJobs()
            def session(ctx):
                try:
                    return self._agent_sessions().get(ctx["session"])
                except Exception:                                    # a conversation that is gone has no record: the caller's own words stand, and the cloud rule still applies
                    return None
            def plan_node(ctx):
                from tadamoo.planner.archives import of_step
                snap = self._plan_service().snapshot(ctx["plan"])
                return of_step(snap["plan"], ctx["node"], snap.get("profile"))

            def routine(ctx):
                return self._routines().scheduler.get(ctx["routine"]).get("rag_archives") or []

            def guarded(fn):
                def run(ctx):
                    try:
                        return fn(ctx)
                    except Exception:                                 # a plan or routine that is gone declares no archive
                        return []
                return run
            def describer():
                """The model that writes summaries and questions for the archives: the function `rag_enrich`, on the loaded model unless the person routed it elsewhere."""
                from tadamoo import llm
                from tadamoo.client import TadamooClient
                return llm.client_for("rag_enrich", TadamooClient(base_url=f"http://127.0.0.1:{self.server.server_address[1]}", api_key=svc.api_key or None))
            global _IMAGES_AUTOSTARTED
            api = RagApi(self._rag_store(), jobs=_RAG_JOBS, service=self._rag_embed(), sync=self._rag_sync(), describer=describer, folders=lambda: [{"name": "Chat", "path": str(chat), "chat": True}]
                          + [{"name": p["name"], "path": p["path"], "chat": False} for p in self._projects().list() if p.get("exists")],
                          sources=lambda: {"session": session, "plan_node": guarded(plan_node), "routine": guarded(routine)}, vault_dir=userdata.path("vault"), tools_dir=userdata.path("tools") / "minio",
                          projects=self._projects(), postgres_tools_dir=userdata.path("tools") / "postgres", wizard_file=userdata.path("setup_wizard.json"))
            api.images.wire()                                                         # our own MinIO (when the images are kept in it) starts on real use and stops after being idle
            api.postgres.wire()                                                       # our own PostgreSQL (when a project points at it) starts on real use and stops after being idle
            if not _IMAGES_AUTOSTARTED:
                _IMAGES_AUTOSTARTED = True
                import atexit
                from serve import rag_images_api, rag_postgres_api
                atexit.register(rag_images_api.stop_all)
                atexit.register(rag_postgres_api.stop_all)
                api.images.autostart()                                                # also up right away, so it is there before the first look at the Knowledge needs it
            return api

        def _voice_rag(self):
            def make():
                from tadamoo import llm
                from tadamoo.rag import realtime
                from serve.voice_consent import Consents
                from serve.voice_rag import VoiceRag
                store, port = self._rag_store(), self.server.server_address[1]
                query = realtime.query_service(models.dirs)
                build = realtime.build_service(models.dirs, lambda: f"http://127.0.0.1:{port}")
                searcher = realtime.Searcher(store, query.provider)
                indexer = realtime.Indexer(store, build.provider, build.rest)
                holder: list = []
                consents = Consents(lambda aid: holder[0].save_always(aid))
                holder.append(VoiceRag(store, searcher, consents, indexer, lambda: llm.registry().swap() is not None))
                return holder[0]
            return voice_rag_api.instance(svc, make)

        def _voice_rag_route(self, method):
            """/api/voice/rag/* (the voice service's token) and /api/voice/consent* (the page): from this PC only."""
            if self.remote_listener or not settings.is_loopback(self.client_address[0]):
                if method == "POST":
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the knowledge archives are used only on the PC the server runs on"}})
            voice_rag_api.route(self, self._voice_rag(), method)

        def _rag_route(self, path, method):
            """/api/rag/*: the knowledge archives, from this PC only."""
            if not settings.is_loopback(self.client_address[0]):
                if method == "POST":
                    self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the knowledge archives are used only on the PC the server runs on"}})
            parts = [p for p in path[len("/api/rag"):].split("/") if p]
            try:
                if method == "GET":
                    if len(parts) == 5 and parts[0] == "archives" and parts[2] == "documents" and parts[4] == "original":
                        got = self._rag().original(parts[1], parts[3])                  # the kept copy, as an attachment that never runs as a page
                        return self._send_file(got["path"], "application/octet-stream", got["name"], False)
                    return self._json(200, self._rag().route_get(parts, parse_qs(urlsplit(self.path).query)))
                try:
                    raw = self._body(upload_limit(parts) + 4096)
                except BadBody as e:
                    return self._json(e.status, {"error": {"message": str(e)}})
                return self._json(200, self._rag().route_post(parts, parse_qs(urlsplit(self.path).query), raw))
            except RagError as e:
                return self._json(404 if e.code == "not_found" else 400, {"error": {"type": "rag", "code": e.code, "message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "rag", "message": str(e)}})

        def _persona_error(self, e: PersonaError):
            return self._json(404 if e.code == "not_found" else 400, {"error": {"type": "personas", "code": e.code, "message": str(e)}})

        def _personas_get(self, path):
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the personalities are shown only on the PC the server runs on"}})
            slug = path[len("/api/personas"):].strip("/")
            q = parse_qs(urlsplit(self.path).query)
            try:
                if not slug:
                    return self._json(200, self._personas().overview())
                return self._json(200, self._personas().get(slug, (q.get("q") or [""])[0][:200], (q.get("kind") or [""])[0], (q.get("section") or [""])[0]))
            except PersonaError as e:
                return self._persona_error(e)

        def _personas_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the personalities are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 17)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api, parts = self._personas(), [p for p in path[len("/api/personas"):].split("/") if p]
                if not parts:
                    return self._json(200, api.create(req))
                if parts == ["presets"]:
                    return self._json(200, api.presets())
                if len(parts) == 2 and parts[1] == "update":
                    return self._json(200, api.update(parts[0], req))
                if len(parts) == 2 and parts[1] == "delete":
                    return self._json(200, api.delete(parts[0], req))
                if len(parts) == 2 and parts[1] == "compose":
                    return self._json(200, api.compose(parts[0], req))
                if len(parts) == 2 and parts[1] == "learn":
                    return self._json(200, api.learn(parts[0], req))
                if len(parts) == 3 and parts[1] == "memory":
                    return self._json(200, api.memory(parts[0], parts[2], req))
                return self._json(404, {"error": {"message": "not found"}})
            except PersonaError as e:
                return self._persona_error(e)
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "personas", "message": str(e)}})

        def _wallet(self) -> WalletApi:
            global _WALLET
            if _WALLET is None:
                _WALLET = WalletApi(lambda: Vault(userdata.path("vault")), lambda: PaymentsBroker(userdata.path("payments"), app_root=Path(__file__).resolve().parents[1], network_time=sntp_offset), BrowserPrefs(userdata.path("browser.json")), userdata.path("browser-profile"),
                                     RuleOfTwoPrefs(userdata.path("rule_of_two.json")), AllowRules(userdata.path("allow_rules.json")),
                                     exec_level.Prefs(userdata.path(exec_level.FILE)))
            return _WALLET

        def _personal(self) -> PersonalMemory:
            global _PERSONAL
            if _PERSONAL is None:
                _PERSONAL = PersonalMemory(userdata.path("personal-memory"), key_dir=userdata.path("vault"))
            return _PERSONAL

        def _memory_worker(self) -> MemoryWorker:
            """Learns from what the person wrote, in the background; it also keeps its queue across restarts, so it starts with the conversations."""
            global _MEM_WORKER
            if _MEM_WORKER is None:
                from tadamoo.client import TadamooClient
                from tadamoo.llm import client_for
                endpoint = f"http://127.0.0.1:{self.server.server_address[1]}"
                worker = MemoryWorker(self._personal(), lambda: client_for("memory", TadamooClient(base_url=endpoint, api_key=svc.api_key or None)),
                                      lambda: gpu_free(svc, mine=max(worker.extractor.last, worker.consolidator.last)))
                _MEM_WORKER = worker
                worker.start()
            return _MEM_WORKER

        def _past(self):
            global _PAST
            if _PAST is None:
                from tadamoo.past import PastIndex
                _PAST = PastIndex(userdata.path("memory") / "past.db")
            return _PAST

        def _card_worker(self):
            global _CARDS
            if _CARDS is None:
                from tadamoo.client import TadamooClient
                from tadamoo.llm import client_for
                from serve.card_worker import BACKFILL_QUIET_S, CardWorker
                endpoint = f"http://127.0.0.1:{self.server.server_address[1]}"
                worker = CardWorker(self._past(), lambda: client_for("memory", TadamooClient(base_url=endpoint, api_key=svc.api_key or None)),
                                    lambda: gpu_free(svc, quiet_s=BACKFILL_QUIET_S, mine=worker.last))
                _CARDS = worker
                worker.start()
            return _CARDS

        def _forgetter(self) -> Forgetter:
            return Forgetter(self._past(), self._personal(), userdata.path(MEMORY_EXPORT), self._personas().store, _diary_store())

        def _diagram_fix_post(self):
            """POST /api/diagram/fix: the page could not draw a diagram; the source and the library's message come back as a corrected source (empty when none)."""
            try:
                raw = self._body(1 << 15)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
            except ValueError:
                return self._json(400, {"error": {"type": "diagram", "message": "send JSON: {\"source\": ..., \"error\": ...}"}})
            if not isinstance(req, dict) or not isinstance(req.get("source"), str):
                return self._json(400, {"error": {"type": "diagram", "message": "send the diagram's source"}})
            from serve import diagram_fix
            client = self._agent_sessions().model_client("technical")
            client.serves = "chat"                           # the diagram is in the Chat page: its route tells whether the source may leave the PC
            fixed = diagram_fix.fix(client, req["source"], req.get("error"))
            return self._json(200, {"source": fixed or ""})

        def _past_forget_post(self):
            """POST /api/past/forget: the model-only chat page asks for everything taken from its conversation to be forgotten."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "conversations are forgotten only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 12)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                chat_id = str(req.get("id") or "") if isinstance(req, dict) else ""
                if not re.fullmatch(r"[A-Za-z0-9_\-]{6,64}", chat_id):
                    raise ValueError("send the chat's id")
                return self._json(200, {"forgotten": self._forgetter().forget("chat-" + chat_id)})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "past", "message": str(e)}})

        def _technical_session_post(self):
            """POST /api/technical-session {"on": bool}: the switch of the whole technical session, shown in the chat header."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the switch is changed only from this PC or a paired device"}})
            try:
                req = json_request(self._body(1 << 12) or b"{}")
                if not isinstance(req, dict) or not isinstance(req.get("on"), bool):
                    raise ValueError("send {\"on\": true} or {\"on\": false}")
                side_uses.set_session(req["on"])
                return self._json(200, {"on": side_uses.session_on()})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "technical_session", "message": str(e)}})

        def _persistence_post(self, file=persistence.FILE, kind="persistence"):
            """POST /api/persistence {"on": bool}: the "work until done" switch, one choice for every conversation. /api/next-steps is the same
            for the card of next steps after a task."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the switch is changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 12) or b"{}")
                if not isinstance(req, dict) or not isinstance(req.get("on"), bool):
                    raise ValueError("send {\"on\": true} or {\"on\": false}")
                return self._json(200, {"on": persistence.Prefs(userdata.path(file)).write(req["on"])})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": kind, "message": str(e)}})

        def _self_limit_decide(self):
            """POST /api/self-limits/decide {"key", "state"}: what the person does with a limit on their list (tadamoo/selflimits.py): `dismissed` takes it off the
            list, so the conversation puts it to them again the next time; `open` puts it back. Answers with the list."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the list is changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 12) or b"{}")
                if not isinstance(req, dict) or not isinstance(req.get("key"), str) or req.get("state") not in ("open", "dismissed"):
                    raise ValueError('send {"key": the limit, "state": "dismissed" or "open"}')
                selflimits.Limits(userdata.path(selflimits.DIR)).decide(req["key"], req["state"])
                return self._json(200, {"limits": self._studies().rows()})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except KeyError:
                return self._json(404, {"error": {"type": "self-limits", "message": "no such limit"}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "self-limits", "message": str(e)}})

        def _studies(self):
            """The studies of TaDaMoo's own limits (serve/self_study.py): one object for the server, with the two models of self-improvement as its clients."""
            global _STUDIES
            if _STUDIES is None or _STUDIES.dir != Path(userdata.path(selflimits.DIR)):
                from serve.self_study import Studies, start_local_release
                from tadamoo import llm
                from tadamoo.client import TadamooClient
                port = self.server.server_address[1]

                def named(function: str) -> str:
                    registry = self._llm().registry
                    prov = registry._find(registry.load(), registry.chosen(function)) or {}
                    return f"{prov.get('name')}: {prov.get('model')}" if prov.get("model") else str(prov.get("name") or "")
                def connectors(query: str) -> str:
                    """What the author of a study finds among the connectors: the lines of the agent's own `connectors_list`, installed and offered."""
                    from tadamoo.integrations.connector_tools import ConnectorsClient, register_connector_tools
                    from tadamoo.tools.registry import ToolRegistry
                    tools = ToolRegistry()
                    register_connector_tools(tools, ConnectorsClient(f"http://127.0.0.1:{port}", svc.api_key or None))
                    return str(tools.execute("connectors_list", {"query": query, "installed": "both"}))
                _STUDIES = Studies(userdata.path(selflimits.DIR), lambda function: llm.client_for(function, TadamooClient(base_url=f"http://127.0.0.1:{port}", api_key=svc.api_key or None)), named,
                                   connectors=connectors)
                _STUDIES.release = lambda: start_local_release(userdata.path(selflimits.DIR))
            return _STUDIES

        def _self_limit_study(self, what: str):
            """POST /api/self-limits/study {"key"}: starts the study of a limit (an author model writes the proposed change, a judge model checks it; nothing of
            TaDaMoo is changed). {"key", "stop": true} stops it; {"key", "notes"} starts it again from the proposal the person read, reworked as their words say. POST /api/self-limits/proposal {"key", "decision": "accept", "refuse" or "revert"}: the person's answer
            to a proposal: a yes is recorded and, where the self-development copy is set up, the change goes into its chain (the sources this server runs from
            are not written); a no puts the limit on their list as the other way; "revert" takes an installed change back out of the chain. Both answer with the list."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the studies are started and answered only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 12) or b"{}")
                if not isinstance(req, dict) or not isinstance(req.get("key"), str):
                    raise ValueError('send {"key": the limit}')
                studies = self._studies()
                if what == "study":
                    studies.stop(req["key"]) if req.get("stop") is True else studies.start(req["key"], req["notes"] if isinstance(req.get("notes"), str) else "")
                else:
                    studies.decide(req["key"], str(req.get("decision") or ""))
                return self._json(200, {"limits": studies.rows()})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except KeyError:
                return self._json(404, {"error": {"type": "self-limits", "message": "no such limit, or no proposal for it"}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "self-limits", "message": str(e)}})

        def _self_copy_post(self):
            """POST /api/self-limits/copy {"action": "sync"[, "language"]}: brings the person's master into the self-development copy; a model joins the files git
            cannot join. {"action": "answer", "choices": {path: {place: "joined", "chain" or "master"}}}: the person's choices for the places the model was not sure
            of. Both answer {"sync": where it stands}. The person's repository is only read."""
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the copy is changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 16) or b"{}")
                if not isinstance(req, dict) or req.get("action") not in ("sync", "answer"):
                    raise ValueError('send {"action": "sync"} or {"action": "answer", "choices": {...}}')
                studies = self._studies()
                done = studies.sync(str(req.get("language") or "")[:40]) if req["action"] == "sync" else studies.sync_answer(req.get("choices"))
                if done is None:
                    return self._json(404, {"error": {"type": "self-limits", "message": "the self-development copy is not set up"}})
                return self._json(200, {"sync": done})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except KeyError:
                return self._json(404, {"error": {"type": "self-limits", "message": "nothing is waiting for an answer"}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "self-limits", "message": str(e)}})

        def _past_chat_post(self):
            """POST /api/past/chat: the model-only chat page, whose conversation lives in the browser, hands over its turns to be indexed."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the chat is indexed only from the PC the server runs on"}})
            try:
                raw = self._body(8 << 20)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                chat_id = str(req.get("id") or "") if isinstance(req, dict) else ""
                if not re.fullmatch(r"[A-Za-z0-9_\-]{6,64}", chat_id) or not isinstance(req.get("messages"), list):
                    raise ValueError("send the chat's id and its messages")
                kept = self._past().add_session("chat-" + chat_id, [m for m in req["messages"] if isinstance(m, dict)], title=str(req.get("title") or "")[:80], kind="chat")
                if kept:
                    self._card_worker().touch("chat-" + chat_id)
                return self._json(200, {"indexed": kept})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "past", "message": str(e)}})

        def _diary(self) -> DiaryApi:
            """The diary with its writer, which starts with the conversations it reads."""
            global _DIARY
            if _DIARY is None:
                from tadamoo.client import TadamooClient
                from tadamoo.llm import client_for
                sessions = self._agent_sessions()
                endpoint = f"http://127.0.0.1:{self.server.server_address[1]}"
                worker = DiaryWorker(_diary_store(), lambda: client_for("memory", TadamooClient(base_url=endpoint, api_key=svc.api_key or None)),
                                     lambda: gpu_free(svc, mine=worker.last), sessions.said_between,
                                     lambda a, b: self._studies().changes_between(a, b, lang_mod.lang()))
                _DIARY = DiaryApi(worker.diary, worker)
                worker.start()
            return _DIARY

        def _memories(self) -> MemoriesApi:
            global _MEMORIES
            if _MEMORIES is None:
                _MEMORIES = MemoriesApi(self._personal(), self._memory_worker(), userdata.path(MEMORY_EXPORT), self._card_worker())
            return _MEMORIES

        def _lessons(self) -> LessonsApi:
            global _LESSONS
            if _LESSONS is None:
                _LESSONS = LessonsApi(lambda: [(p["name"], Path(p["path"])) for p in self._projects().list() if p.get("exists")]
                                      + [("Chat", userdata.path("chat-workspace"))], userdata.path("lessons"))
            return _LESSONS

        def _served_model_info(self):
            """The model this server has loaded, as a benchmark run records it; None when none is loaded."""
            if not svc.loaded():
                return None
            path = getattr(svc.engine, "model_path", "") or ""
            return {"name": svc.model, "file": path, "quantisation": models._quant(Path(path).name) or "" if path else "",
                    "endpoint": f"http://127.0.0.1:{self.server.server_address[1]}"}

        def _gpu_busy_reason(self) -> str:
            """Why the GPU should not be given to a benchmark now ("" when it is free): a conversation, a job of the server, an agent, or another process."""
            if svc.loading:
                return "the model is loading"
            slots = svc.slot_stats()
            if slots["active"] or slots["queue_depth"]:
                return "the server is answering a conversation"
            if models.JOBS.running() or benchrun.JOBS.running():
                return "a conversion or a model test is running"
            if _RUNNER is not None and _RUNNER.view().get("active"):
                return "an agent run is working"
            try:
                util = ((svc.telemetry.snapshot().get("now") or {}).get("gpus") or [{}])[0].get("util")
            except Exception:  # noqa: BLE001 - no telemetry: nothing to add
                util = None
            if isinstance(util, (int, float)) and util >= GPU_BUSY_UTIL_PCT:
                return f"another program is using the GPU ({int(util)}% busy)"
            return ""

        def _benchmarks(self) -> BenchApi:
            global _BENCHMARKS
            if _BENCHMARKS is None:
                _BENCHMARKS = BenchApi(userdata.path("benchmarks"), benchrun.power_limit_w, self._served_model_info, self._gpu_busy_reason, userdata.path("lessons"))
            return _BENCHMARKS

        def _benchmarks_get(self, path):
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the benchmarks are shown only on the PC the server runs on"}})
            query = {k: v[0][:200] for k, v in parse_qs(urlsplit(self.path).query).items() if v}
            try:
                return self._json(200, self._benchmarks().get(path[len("/api/bench"):].lstrip("/") or "overview", query))
            except BenchApiError as e:
                return self._json(e.status, {"error": {"type": e.kind, "message": str(e)}})

        def _benchmarks_post(self, what):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the benchmarks are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 21)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                return self._json(200, self._benchmarks().post(what, req))
            except BenchApiError as e:
                return self._json(e.status, {"error": {"type": e.kind, "message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "bench", "message": str(e)}})

        def _learned(self) -> LearnedApi:
            global _LEARNED
            if _LEARNED is None:
                _LEARNED = LearnedApi(userdata.path("learned"))
            return _LEARNED

        def _learned_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the learned capabilities are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                return self._json(200, self._learned().post(path[len("/api/learned/"):], req))
            except (LearnedError, ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "learned", "message": str(e)}})

        def _lessons_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the lessons are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                return self._json(200, self._lessons().post(path[len("/api/lessons/"):], req))
            except (LessonsError, ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "lessons", "message": str(e)}})

        def _memories_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the memories are changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path.startswith("/api/diary/"):
                    return self._json(200, self._diary().post(path[len("/api/diary/"):], req))
                return self._json(200, self._memories().post(path[len("/api/memories/"):], req))
            except (DiaryError, PersonalMemoryError, ValueError, TypeError) as e:
                return self._json(400, {"error": {"type": "memories", "message": str(e)}})

        def _export_post(self):
            """The conversation as a file (docx, md, pdf, html, odt). The body holds the page's snapshot and the person's selection."""
            try:
                raw = self._body(export_api.BODY_MAX)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                local = not self.remote_listener and settings.is_loopback(self.client_address[0])
                out = _EXPORT.run(req, local)
            except PermissionError as e:
                return self._json(403, {"error": {"type": "forbidden", "message": str(e)}})
            except (ExportError, ValueError, TypeError, RecursionError) as e:
                return self._json(400, {"error": {"type": "export", "message": str(e)}})
            if out.token:
                return self._json(200, {"token": out.token, "name": out.name})
            self.send_response(200)
            self.send_header("Content-Type", out.content_type)
            self.send_header("Content-Disposition", export_api.disposition(out.name))
            self.send_header("X-Tadamoo-Filename", urllib.parse.quote(out.name, safe=""))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(out.data)))
            self.end_headers()
            self.wfile.write(out.data)

        def _export_held(self, token):
            """The page the desktop app prints to PDF, once, to this PC only; the token is the permission."""
            held = None
            if not self.remote_listener and settings.is_loopback(self.client_address[0]) and token.isalnum() and len(token) == 32:
                held = _EXPORT.take(token)
            if held is None:
                return self._json(404, {"error": {"message": "not found"}})
            data, ctype, _ = held
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Security-Policy", export_api.HELD_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authenticator_offer(self):
            """A paired phone hands over a QR it scanned; nothing reaches the vault until the person confirms on the PC."""
            try:
                req = json_request(self._body(1 << 16) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                self._json(200, self._wallet().authenticator_offer(req))
            except BadBody as e:
                self._json(e.status, {"error": {"message": str(e)}})
            except (WalletError, ValueError, TypeError) as e:
                self._json(400, {"error": {"message": str(e)}})

        def _wallet_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the vault is changed only from the PC the server runs on"}})
            try:
                raw = self._body(10 << 20)                         # a file of logins can be large
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api, action = self._wallet(), path[len("/api/wallet/"):]
                if action == "entry":
                    return self._json(200, {"entry": api.put_entry(req)})
                if action == "reveal":
                    return self._json(200, api.reveal(req))
                if action == "import":
                    return self._json(200, api.import_logins(req))
                if action == "authenticator/scan":
                    return self._json(200, api.authenticator_scan(req))
                if action == "authenticator/waiting":
                    return self._json(200, api.authenticator_waiting())
                if action == "authenticator/preview":
                    return self._json(200, api.authenticator_preview(req))
                if action == "authenticator/import":
                    return self._json(200, api.authenticator_import(req))
                if action == "backup":
                    return self._json(200, api.backup(req))
                if action == "restore":
                    return self._json(200, api.restore(req))
                if action == "entry/delete":
                    return self._json(200, api.delete_entry(req.get("id")))
                if action == "system":
                    return self._json(200, api.put_system(req))
                if action == "system/remove":
                    return self._json(200, api.remove_system(req.get("id")))
                if action == "phrase":
                    return self._json(200, api.phrase(req))
                if action == "grant":
                    return self._json(200, api.grant(req))
                if action == "revoke":
                    return self._json(200, api.revoke(req.get("id")))
                if action == "browser":
                    return self._json(200, api.set_browser(req))
                if action == "rule-of-two":
                    return self._json(200, api.set_rule_of_two(req))
                if action == "exec-level":
                    return self._json(200, api.set_exec_level(req))
                if action == "allow-rules":
                    return self._json(200, api.set_allow_rules(req))
                if action == "browser/signin":
                    return self._json(200, api.signin_window(req))
                if action == "browser/forget":
                    return self._json(200, api.forget_signins())
                return self._json(404, {"error": {"message": "not found"}})
            except (WalletError, VaultError, ValueError, TypeError, PermissionError) as e:
                return self._json(400, {"error": {"type": "wallet", "message": str(e)}})

        def _mcp_auth_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "signing in is done only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api = self._mcp_auth()
                last = path.rsplit("/", 1)[-1]
                if last == "start":
                    return self._json(200, api.start(req.get("id")))
                if last == "client":
                    return self._json(200, api.set_client(req.get("id"), req.get("client_id"), req.get("client_secret"), req.get("vault_entry")))
                return self._json(200, api.sign_out(req.get("id")))
            except McpAuthError as e:
                return self._json(409 if e.code == "gone" else 400, {"error": {"type": "mcp_auth", "message": str(e), "code": e.code}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})

        def _llm(self) -> LlmApi:
            global _LLM
            if _LLM is None:
                from tadamoo import llm
                _LLM = LlmApi(llm.registry())
                _LLM.usage = UsageLog()
                plans_mod_registry = _LLM.registry
                if _PLANS is not None:
                    _PLANS.registry = plans_mod_registry
            if _LLM.local_status is None:
                def local_status():
                    other = engine_host.HOST.facts()                     # Strata, while it serves in place of Basalt-Plus
                    if other is not None:
                        return {"loaded": None if other["loading"] else True, "model": other["model"], "context": other["max_context"], "declared": 0}
                    return {"loaded": None if svc.loading else svc.loaded(), "model": svc.model if svc.loaded() else "",
                            "context": svc.engine.max_context if svc.loaded() else getattr(svc.engine, "configured_ctx", 0),
                            "declared": (getattr(getattr(svc, "supervisor", None), "facts", None) or {}).get("context_length") or 0}      # None: still loading
                _LLM.local_status = local_status
            svc.llm_registry = _LLM.registry                 # where serve/technical.py reads the person's choices
            return _LLM

        def _decision(self):
            global _DECISION
            if _DECISION is None:
                from serve import decision_api, voice_engines_env
                from tadamoo import llm
                _DECISION = decision_api.DecisionApi(llm.registry(), userdata.path(""), voice_engines_env.default_root)
            return _DECISION

        def _decision_get(self, path, query):
            """GET /api/decision/download/plan?id=MODEL | status: the plan of a decision model's download and the download that runs, from this PC only."""
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "the decision models are downloaded only from the PC the server runs on"}})
            from serve.decision_api import DecisionApiError
            try:
                if path == "/api/decision/download/status":
                    return self._json(200, downloads.DOWNLOADS.status())
                return self._json(200, self._decision().download_plan((query.get("id") or [""])[0]))
            except DecisionApiError as e:
                return self._json(400, {"error": {"type": "decision", "message": str(e), "code": e.code}})
            except (models.Refused, downloads.DownloadError) as e:
                return self._voice_error(e)

        def _decision_post(self, path):
            """POST /api/decision/choose (a typed question for the engine a function is pointed at; any caller with the key), desktop (where a voice command for the desktop goes and whether it asks) and, from this PC only,
            engines | engines/ID | engines/ID/remove | engines/ID/load | unload | test | assign | models-dir (serve/decision_api.py)."""
            parts = path[len("/api/decision/"):].split("/")
            if parts not in (["choose"], ["desktop"]) and not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the decision engines can be changed only from the PC the server runs on"}})
            if parts in (["choose"], ["desktop"]) and not self._authorized():
                self._discard_body()
                return
            try:
                raw = self._body(1 << 16)
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            from serve.decision_api import DecisionApiError
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api = self._decision()
                if parts == ["choose"]:
                    return self._json(200, api.choose(req))
                if parts == ["desktop"]:
                    return self._json(200, api.desktop({**req, "level": permission_levels().get("voice")}))          # the level is the channel's, never the caller's
                if parts == ["engines"]:
                    return self._json(200, api.add_engine(req))
                if parts == ["assign"]:
                    return self._json(200, api.assign(req.get("function"), req.get("engine")))
                if parts == ["models-dir"]:
                    return self._json(200, api.set_models_dir(req.get("path")))
                if parts == ["download"]:
                    return self._json(202, api.download(req))
                if parts == ["download", "cancel"]:
                    return self._json(200, api.download_cancel())
                if len(parts) == 2 and parts[0] == "engines":
                    return self._json(200, api.update_engine(parts[1], req))
                if len(parts) == 3 and parts[0] == "engines":
                    action = {"remove": api.remove_engine, "load": api.load, "unload": api.unload, "test": api.test}.get(parts[2])
                    if action:
                        return self._json(200, action(parts[1]))
            except DecisionApiError as e:
                return self._json(409 if e.code in ("not_allowed", "gone", "engine") else 400, {"error": {"type": "decision", "message": str(e), "code": e.code}})
            except (models.Refused, downloads.DownloadError) as e:
                return self._voice_error(e)
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _setup_get(self, path):
            """GET /api/setup | models | queue: the setup wizard's facts, the ready models on Hugging Face, its downloads (serve/setup_api.py)."""
            if path == "/api/setup/models":
                refresh = parse_qs(urlsplit(self.path).query).get("refresh", ["0"])[0] in ("1", "true")
                return self._json(200, setup_api.models_listing(refresh))
            if path == "/api/setup/queue":
                return self._json(200, setup_api.QUEUE.status())
            self._json(200, setup_api.info(svc, self._llm(), permission_levels()))

        def _setup_post(self, path):
            """POST /api/setup/draft | forget | queue | queue/cancel | apply, from this PC only."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the setup wizard runs only on the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 17) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                part = path[len("/api/setup/"):]
                if part == "draft":
                    return self._json(200, setup_api.save_draft(req))
                if part == "forget":
                    return self._json(200, setup_api.forget_draft())
                if part == "queue":
                    return self._json(200, setup_api.QUEUE.add(req.get("items") or []))
                if part == "queue/cancel":
                    return self._json(200, setup_api.QUEUE.cancel())
                if part == "apply":
                    return self._json(200, setup_api.apply(req, self._llm(), permission_levels()))
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError, OSError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _llm_post(self, path):
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "providers can be changed only from the PC the server runs on"}})
            try:
                raw = self._body(1 << 16)                              # read first: a refusal must not leave a body unread
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            parts = path[len("/api/llm/"):].split("/")
            try:
                req = json_request(raw or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api = self._llm()
                if parts == ["providers"]:
                    return self._json(200, {"provider": api.add_provider(req)})
                if parts == ["providers", "order"]:
                    return self._json(200, api.order_providers(req))
                if len(parts) == 2 and parts[0] == "providers":
                    return self._json(200, {"provider": api.update_provider(parts[1], req)})
                if len(parts) == 3 and parts[0] == "providers" and parts[2] == "remove":
                    return self._json(200, api.remove_provider(parts[1]))
                if len(parts) == 3 and parts[0] == "providers" and parts[2] == "test":
                    return self._json(200, api.test(parts[1]))
                if parts == ["primary"]:
                    return self._json(200, api.set_primary(req))
                if parts == ["models"]:
                    return self._json(200, api.models(req))
                if parts == ["try"]:
                    return self._json(200, api.try_form(req))
                if parts == ["technical"]:
                    return self._json(200, api.setup_technical(req))
                if parts == ["technical", "force"]:
                    return self._json(200, api.force_technical(req.get("on")))
                if parts == ["assign"]:
                    return self._json(200, api.assign(req.get("function"), req.get("provider")))
                if parts == ["import"]:
                    return self._json(200, api.import_shared(req.get("path")))
                # --- council settings: begin ---
                if parts == ["council"]:
                    return self._json(200, api.set_council(req))
                # --- council settings: end ---
            except LlmError as e:
                return self._json(409 if e.code in ("not_allowed", "gone") else 400, {"error": {"type": "llm", "message": str(e), "code": e.code}})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _routines(self) -> RoutinesApi:
            global _ROUTINES
            sessions = self._agent_sessions()
            if _ROUTINES is None:
                tel = getattr(svc, "telemetry", None)       # the power the GPUs draw, for the energy of each run
                _ROUTINES = RoutinesApi(userdata.path("journal"), sessions,
                                        power_source=(lambda: tel.snapshot()["now"].get("gpus") or []) if tel else None,
                                        plan_paused=lambda plan_id: self._plan_service().is_paused(plan_id),
                                        plan_context=lambda plan_id: self._plan_service().template_context(plan_id),
                                        plan_inference=lambda plan_id: self._plan_service().inference_of(plan_id),
                                        knowledge=lambda ref, action, cancel: self._rag().syncing.scheduled(ref, action, cancel))
                _ROUTINES.scheduler.tick_hooks.append(self._watch_plans)
                _ROUTINES.scheduler.tick_hooks.append(self._watch_mods)
            return _ROUTINES

        def _launch_plan_run(self, plan_id, name, text):
            """Starts a conversation of the agent (Automatic, in the chat folder) that carries a plan on: one routine for each plan, run by hand."""
            scheduler = self._routines().scheduler
            text = text[:3900]                                  # a routine's task is at most 4000 characters
            key = "planrun:" + plan_id
            row = next((r for r in scheduler.view()["routines"] if r.get("dedup_key") == key), None)
            if row:
                routine = scheduler.update(row["id"], name=name, prompt=text)
            else:
                folder = userdata.path("chat-workspace")
                folder.mkdir(parents=True, exist_ok=True)
                routine = scheduler.add(name, text, str(folder), PLAN_RUN_SCHEDULE, dedup_key=key, link={"plan": plan_id})
            scheduler.run_now(routine["id"])

        def _plan_run_active(self, plan_id):
            """Whether the conversation that carries this plan on is running or waiting to run."""
            view = self._routines().scheduler.view()
            row = next((r for r in view["routines"] if r.get("dedup_key") == "planrun:" + plan_id), None)
            return bool(row) and (row["id"] in view["running"] or row["id"] in view["queued"])

        def _watch_mods(self, now):
            """Once a day, when the clock turns, the program looks at whether Claude Code's mod API or an installed mod has a newer version, and keeps what it found for the Mods tab."""
            from tadamoo.mods import updates
            registry = _mods_registry()
            global _MODS_CHECKING
            if _MODS_CHECKING or not registry.installed() or not updates.due(registry):
                return
            _MODS_CHECKING = True

            def work():
                global _MODS_CHECKING
                try:
                    updates.run(registry, fetch=True)
                except Exception:
                    pass
                finally:
                    _MODS_CHECKING = False
            threading.Thread(target=work, name="mods-updates", daemon=True).start()

        def _watch_plans(self, now):
            """The clock of the routines also lets the plans work out their own waits and values; no plan on disk, nothing is made or opened."""
            if _PLANS is None and next((userdata.path("planner") / "plans").glob("*.json"), None) is None:
                return
            self._plan_service().watch_tick(now)

        def _file_owners(self) -> "FileOwners":
            global _FILE_OWNERS
            if _FILE_OWNERS is None:
                _FILE_OWNERS = FileOwners(userdata.path(FILE_OWNERS_FILE))
            return _FILE_OWNERS

        def _file_owners_get(self, path):
            if path == "/api/file-owners":
                return self._json(200, {"files": self._file_owners().list()})
            self._json(404, {"error": {"message": "not found"}})

        def _file_owners_post(self, path):
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "file ownership can be changed only from the PC the server runs on"}})
            store = self._file_owners()
            try:
                req = json_request(self._body() or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path == "/api/file-owners/set":
                    owner = self._agent_sessions().resolve(req.get("owner"))
                    if owner is None:
                        return self._json(404, {"error": {"type": "target", "message": f"No conversation is called '{req.get('owner')}'.", "code": "gone"}})
                    return self._json(200, {"file": store.set(req.get("path"), owner, req.get("mode", "owner"))})
                if path == "/api/file-owners/remove":
                    return self._json(200, {"removed": store.remove(req.get("path"))})
            except OwnersError as e:
                return self._json(400, {"error": {"message": str(e), "field": e.field}})
            self._json(404, {"error": {"message": "not found"}})

        @staticmethod
        def _base_kind(query: Dict[str, Any]) -> str:
            kind = (query.get("kind") or ["chat"])[0]
            return kind if kind in ("chat", "agent") else "chat"

        def _sessions_base_get(self):
            kind = self._base_kind(parse_qs(urlsplit(self.path).query))
            chosen = userdata.chosen_sessions_base(kind)
            self._json(200, {"current": str(userdata.sessions_base(kind) / "sessions"), "default": str(userdata.path("journal") / "sessions"),
                             "chosen": chosen is not None, "running": _SESSIONS.running_count() if _SESSIONS is not None else 0})

        def _sessions_base_post(self, path):
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the conversations' folder can be changed only from the PC the server runs on"}})
            kind = self._base_kind(parse_qs(urlsplit(self.path).query))
            try:
                req = json_request(self._body() or b"{}")
                if not isinstance(req, dict) or not isinstance(req.get("path"), str) or not req["path"].strip():
                    raise ValueError("send the full path of the folder in `path`")
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e), "field": "path"}})
            running = _SESSIONS.running_count() if _SESSIONS is not None else 0
            try:
                if path == "/api/sessions-base/check":
                    return self._json(200, sessions_move.inspect(userdata.sessions_base(kind), Path(req["path"].strip()), running))
                self._json(200, sessions_move.move(userdata.sessions_base(kind), Path(req["path"].strip()), running, kind))
            except sessions_move.MoveError as e:
                self._json(409, {"error": {"type": "move", "code": e.code, "message": e.message}})

        def _pskills(self) -> PersonalSkillsApi:
            global _PSKILLS
            if _PSKILLS is None:
                _PSKILLS = PersonalSkillsApi(userdata.path("personal-skills"))
            return _PSKILLS

        def _pskills_get(self, path):
            if not self._local_or_device():
                return self._json(403, {"error": {"type": "forbidden", "message": "personal skills can be used only from the PC the server runs on or a phone with a key"}})
            parts = path[len("/api/personal-skills"):].strip("/").split("/")
            try:
                api = self._pskills()
                if parts == [""]:
                    return self._json(200, api.overview())
                if len(parts) == 1:
                    return self._json(200, api.get(parts[0]))
                if len(parts) == 2 and parts[1] == "export":
                    data = api.export(parts[0])
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f'attachment; filename="{parts[0]}.pskill"')
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                    return
            except SkillError as e:
                return self._json(400, {"error": {"type": "skill", "message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _pskills_post(self, path):
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "personal skills can be changed only from the PC the server runs on or a phone with a key"}})
            parts = path[len("/api/personal-skills"):].strip("/").split("/")
            try:
                api = self._pskills()
                req = json_request(self._body(1 << 20) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if parts == ["import"]:                                     # the .pskill file, a small zip, in base64
                    return self._json(200, api.import_file(req.get("data")))
                if parts == [""]:
                    return self._json(200, api.save(req))
                if parts == ["check"]:
                    return self._json(200, api.check(req.get("script")))
                if parts == ["preview"]:
                    return self._json(200, api.preview(req.get("params"), req.get("values")))
                if len(parts) == 2 and parts[1] == "delete":
                    return self._json(200, api.delete(parts[0]))
                if len(parts) == 2 and parts[1] == "restore":
                    return self._json(200, api.restore(parts[0], req.get("version")))
            except SkillError as e:
                return self._json(400, {"error": {"type": "skill", "message": str(e)}})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _routines_get(self, path):
            try:
                if path == "/api/routines":
                    return self._json(200, self._routines().overview())
                q = parse_qs(urlsplit(self.path).query)
                return self._json(200, self._routines().runs((q.get("id") or [""])[0], (q.get("limit") or ["50"])[0]))
            except RoutineError as e:
                return self._json(400, {"error": {"type": "routine", "message": str(e), "code": e.code}})

        def _routines_post(self, path):
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "routines can be changed only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 16) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                api, parts = self._routines(), path[len("/api/routines"):].strip("/").split("/")
                if parts == [""]:
                    return self._json(200, api.create(req))
                if parts == ["cancel"]:
                    return self._json(200, api.cancel())
                if parts == ["stop"]:
                    return self._json(200, api.stop(req))
                if len(parts) == 2:
                    return self._json(200, api.act(parts[0], parts[1], req))
            except RoutineError as e:
                return self._json(404 if e.code == "gone" else 400, {"error": {"type": "routine", "message": str(e), "code": e.code}})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _fs_get(self, path):
            """The files of this PC a phone browses: where to start, what is in a folder, and a file."""
            api = FilesApi(lambda: [(p["name"], Path(p["path"])) for p in self._projects().list() if p.get("exists")]
                           + [("Chat", userdata.path("chat-workspace"))])
            query = parse_qs(urlsplit(self.path).query)
            try:
                if path == "/api/files/roots":
                    return self._json(200, {"roots": api.roots()})
                if path == "/api/files/list":
                    return self._json(200, api.list((query.get("path") or [""])[0]))
                if path == "/api/files/read":
                    file, name = api.file((query.get("path") or [""])[0])
                    return self._send_file(file, "application/octet-stream", name, inline=False)
            except FilesError as e:
                return self._json(404 if e.code in ("not_file", "not_folder") else 400, {"error": {"type": "files", "message": str(e), "code": e.code}})
            self._json(404, {"error": {"message": "not found"}})

        def _remote_view(self) -> dict:
            remote = svc.remote
            tailscale = tailscale_status()
            return {"tailscale": tailscale, "enabled": remote.enabled, "listening": remote.listening, "address": remote.address(tailscale.get("ip") or ""),
                    "listen": remote.listen, "error": remote.error, "keys": svc.keys.list(), "install": _INSTALLER.view(), "port": remote.port,
                    "limits": {"phone_chooses": remote.phone_chooses, "max_mode": remote.max_mode, "rules": remote.rules, "modes": list(MODE_ORDER), "key_days": KEY_TTL_DAYS}}

        def _remote_get(self):
            if not settings.is_loopback(self.client_address[0]):
                return self._json(403, {"error": {"type": "forbidden", "message": "phones are set up only from the PC the server runs on"}})
            self._json(200, self._remote_view())

        def _remote_post(self, path):
            """Set phones up: turn them on or off, make and take away keys, install and connect Tailscale. Only from this PC."""
            if not settings.is_loopback(self.client_address[0]):
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "phones are set up only from the PC the server runs on"}})
            try:
                req = json_request(self._body(1 << 14) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                action = path[len("/api/remote/"):]
                if action in ("enable", "disable"):
                    svc.remote.set_enabled(action == "enable")
                    return self._json(200, self._remote_view())
                if action == "keys/create":
                    row, key = svc.keys.create(req.get("label"), req.get("days"))
                    return self._json(200, {"key": key, "row": row, **self._remote_view()})
                if action == "keys/renew":
                    row = svc.keys.renew(req.get("id"), req.get("days"))
                    if row is None:
                        return self._json(404, {"error": {"message": "That key is not there any more."}})
                    return self._json(200, {"row": row, **self._remote_view()})
                if action == "listen":
                    svc.remote.set_listen(req.get("listen"))
                    return self._json(200, self._remote_view())
                if action == "limits":
                    svc.remote.set_limits(req.get("max_mode"), req.get("rules"), req.get("phone_chooses"))
                    return self._json(200, self._remote_view())
                if action == "keys/show":
                    found = svc.keys.reveal(req.get("id"))
                    if found is None:
                        return self._json(404, {"error": {"message": "That key cannot be shown again: take it away and make a new one."}})
                    return self._json(200, {"key": found[1], "row": {"label": found[0]}, **self._remote_view()})
                if action == "keys/revoke":
                    if not svc.keys.revoke(req.get("id")):
                        return self._json(404, {"error": {"message": "That key is not there any more."}})
                    return self._json(200, self._remote_view())
                if action == "tailscale/install":
                    return self._json(200, {**self._remote_view(), "install": _INSTALLER.start()})
                if action == "tailscale/up":
                    result = tailscale_up(hostname=str(req.get("hostname") or "").strip())
                    return self._json(200, {**self._remote_view(), "up": result})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        def _projects_with_sessions(self) -> List[Dict[str, Any]]:
            """The folders of Agentic coding, with every folder some conversation works in that is not the Chat's own: a conversation made in a
            folder (the terminal's `tadamoo`, an older one) shows there with the others of that folder."""
            store = self._projects()
            listed = store.list()
            mgr = self._agent_sessions()
            own = [p for p in (getattr(mgr, "default_workspace", None), userdata.path("chat-workspace"), userdata.path("journal")) if p]
            for folder in mgr.folders():
                path = Path(folder)
                if any(_inside(path, o) for o in own) or any(_same_dir(path, Path(p["path"])) for p in listed):
                    continue
                if path.is_dir():
                    try:
                        listed.append(store.add(folder))
                    except Exception:                     # a folder the agent may not work in stays out of the list
                        pass
            return store.list()

        def _projects(self) -> ProjectStore:
            return _project_store()

        def _chat_folders(self) -> ChatFolderStore:
            return _chat_folder_store()

        def _tasks_view(self) -> dict:
            """Every open task of every folder, flat, for the programs that report to the register and read it back: `status` is the state."""
            rows = []
            for f in _task_folders():
                if Path(f["path"]).is_dir():
                    for r in TaskBoard(f["path"], userdata.path("planner") / "plans").view():
                        rows.append({"id": r["id"], "title": r["title"], "state": r["state"], "status": r["state"], "parent": r["parent"], "children": r["meta"].get("children", []),
                                     "done": r["done"], "missing": r["missing"], "result": r["missing"] if r["state"] == "blocked" else r["done"], "metadata": r["meta"],
                                     "links": r["links"], "by": r["by"], "created": r["created"], "updated": r["updated"], "project": f["path"], "project_name": f["name"]})
            return {"schema": "2.0", "tasks": rows}

        def _agent_sessions(self) -> SessionManager:
            global _SESSIONS
            if _SESSIONS is None:
                _SESSIONS = SessionManager(userdata.sessions_base("chat"), f"http://127.0.0.1:{self.server.server_address[1]}",
                                           svc.api_key or "", board=_APPROVALS, default_workspace=userdata.path("chat-workspace"),
                                           agent_directory=userdata.sessions_base("agent"),
                                           file_owners_path=userdata.path(FILE_OWNERS_FILE),
                                           attachments_dir=userdata.path("attachments"), outputs_dir=userdata.path("outputs"),
                                           vault_dir=userdata.path("vault"), payments_dir=userdata.path("payments"),
                                           browser_prefs=BrowserPrefs(userdata.path("browser.json")).read, computer_prefs=ComputerPrefs(userdata.path("computer.json")), phone_prefs=voice_settings.telephony, knowledge_flags=KnowledgePrefs(userdata.path("knowledge.json")).flags,
                                           intake_flags=IntakePrefs(userdata.path("intake.json")).flags,
                                           gate_flags=GatePrefs(userdata.path("gate.json")).flags, coding=CodingPrefs(userdata.path("coding.json")),
                                           plan_effort=lambda plan_id, node_id: self._plan_service().node_effort(plan_id, node_id),
                                           rule_of_two=RuleOfTwoPrefs(userdata.path("rule_of_two.json")).read, allow_rules=AllowRules(userdata.path("allow_rules.json")),
                                           rule_of_two_prefs=RuleOfTwoPrefs(userdata.path("rule_of_two.json")),
                                           browser_profile=userdata.path("browser-profile"), plan_effect=self._plan_effect_sink(),
                                           skills_dir=userdata.path("personal-skills"), projects=self._projects(), chat_folders=self._chat_folders(),
                                           personal_dir=userdata.path("personal-memory"), personal_keys=userdata.path("vault"), personas_dir=userdata.path("personas"), rag_dir=userdata.path("rag"), media_file=userdata.path("media.json"), learn=self._memory_worker().offer, past=self._past(),
                                           exec_level_file=userdata.path(exec_level.FILE), persistence_file=userdata.path(persistence.FILE), next_steps_file=userdata.path(nextsteps.FILE), self_dir=userdata.path(selflimits.DIR), lessons_dir=userdata.path("lessons"), forgetter=self._forgetter(), cards=self._card_worker(), persona_learning=self._persona_learning(), boards=_board_for, mods=_mods_registry())
                _PERSONA_LEARNING.source = _SESSIONS.learning_source
                _SESSIONS.plan_mods = lambda plan_id: self._plan_service().mods_of(plan_id)       # what a plan turns on or off among the mods
                threading.Thread(target=_SESSIONS.index_all_past, name="past-backfill", daemon=True).start()      # the conversations saved before the index
                self._diary()                             # writes the page of each day that is over
                studies = self._studies()                 # a change of TaDaMoo put in use by a restart is told to the conversation that asked for it
                studies.deliver, studies.idle = _SESSIONS.deliver, lambda: not _SESSIONS.at_work()
                studies.after_start()
                self._routines()                          # the clock of the routines starts with the conversations
            return _SESSIONS

        def _targets(self) -> TargetManager:
            global _TARGETS
            mgr = self._agent_sessions()
            if _TARGETS is None or _TARGETS.sessions is not mgr:
                _TARGETS = TargetManager(mgr, _board_for, lambda: _CHANGES.load().get("edits", []))
            return _TARGETS

        def _plan_effect_sink(self):
            """What the conversations tell the plans: an action done while a plan's step was being worked on is written on the step."""
            service = self._plan_service()

            def note(plan_id, node_id, tool, effect, what):
                service.handle_event(plan_id, {"type": "plan:note_effect", "node_id": node_id, "tool": tool, "effect": effect, "what": what, "actor": "system"})
            return note

        def _agent_get(self, path):
            parts = path[len("/api/agent/"):].split("/")
            try:
                if parts[0] == "traces":
                    return self._traces_get(parts)
                if parts == ["deliveries"]:
                    query = parse_qs(urlsplit(self.path).query)
                    return self._json(200, {"deliveries": self._agent_sessions().deliveries.entries((query.get("state") or [""])[0], (query.get("session") or [""])[0])})
                if parts[0] == "sessions":
                    mgr = self._agent_sessions()
                    if parts == ["sessions"]:
                        return self._json(200, mgr.view((parse_qs(urlsplit(self.path).query).get("window") or [""])[0]))
                    if parts == ["sessions", "tree"]:
                        return self._json(200, mgr.tree())
                    if parts == ["sessions", "mentions"]:                      # the "@" picker: the other conversations, newest use first, a page at a time
                        q = parse_qs(urlsplit(self.path).query)
                        return self._json(200, mgr.mention_list((q.get("exclude") or [""])[0], (q.get("q") or [""])[0], (q.get("offset") or ["0"])[0], (q.get("limit") or ["10"])[0]))
                    if len(parts) == 3 and parts[2] == "inference-now":                   # the settings a command run by this conversation takes, read at every call
                        if mgr.sender_of(self.headers.get(TOKEN_HEADER)) != mgr.resolve(parts[1]):
                            return self._json(403, {"error": {"type": "forbidden", "code": "not_a_conversation", "message": "only the conversation's own commands read this"}})
                        return self._json(200, mgr.inference_now(parts[1]))
                    if len(parts) == 3 and parts[2] == "status":
                        return self._json(200, mgr.status(parts[1]))
                    if len(parts) == 3 and parts[2] == "digest":
                        return self._json(200, mgr.digest(parts[1], (parse_qs(urlsplit(self.path).query).get("n") or ["20"])[0]))
                    # --- conversation nodes: begin ---
                    if parts == ["sessions", "nodes"]:
                        return self._json(200, mgr.node_tree())
                    if len(parts) == 3 and parts[2] == "switch-cost":
                        return self._json(200, mgr.switch_cost(parts[1], (parse_qs(urlsplit(self.path).query).get("current") or [""])[0]))
                    # --- conversation nodes: end ---
                    if parts == ["sessions", "compares"]:
                        return self._json(200, mgr.compare_list())
                    if len(parts) == 3 and parts[1] == "compares":
                        return self._json(200, mgr.compare_result(parts[2]))
                    if len(parts) == 3 and parts[2] == "back-impact":
                        return self._json(200, mgr.back_impact(parts[1], int((parse_qs(urlsplit(self.path).query).get("turn", ["0"])[0]) or 0)))
                    if len(parts) >= 3 and parts[2] == "targets":
                        return self._json(200, self._targets().get_route(parts[1], parts[3:]))
                    if len(parts) == 3 and parts[2] == "events":
                        after = int((parse_qs(urlsplit(self.path).query).get("after", ["0"])[0]) or 0)
                        return self._json(200, mgr.events(parts[1], after))
                    if len(parts) == 3 and parts[2] == "history":
                        return self._json(200, mgr.history(parts[1]))
                    if len(parts) == 3 and parts[2] == "file":
                        query = parse_qs(urlsplit(self.path).query)
                        file, name = mgr.workspace_file(parts[1], (query.get("path") or [""])[0])
                        shown = PICTURE_TYPES.get(file.suffix.lower().lstrip(".")) if (query.get("inline") or [""])[0] == "1" else None
                        return self._send_file(file, shown or "application/octet-stream", name, inline=shown is not None)
                    if len(parts) == 3 and parts[2] == "file-convert":
                        query = parse_qs(urlsplit(self.path).query)
                        file, name = mgr.workspace_file(parts[1], (query.get("path") or [""])[0])
                        return self._send_converted(file, name, query)
                    if len(parts) == 3 and parts[2] == "checkpoints":
                        return self._json(200, checkpoints_api.listing(mgr.get(parts[1])))
                    if len(parts) == 3 and parts[2] == "snapshots":
                        return self._json(200, mgr.snapshots(parts[1]))
                    if len(parts) == 3 and parts[2] == "copy":
                        return self._json(200, mgr.copy_changes(parts[1]))
                    if len(parts) == 4 and parts[2] == "copy" and parts[3] == "diff":
                        return self._json(200, mgr.copy_diff(parts[1], (parse_qs(urlsplit(self.path).query).get("path") or [""])[0]))
                    if len(parts) == 3 and parts[2] == "diff":
                        q = parse_qs(urlsplit(self.path).query)
                        return self._json(200, mgr.snapshot_diff(parts[1], (q.get("a") or [""])[0], (q.get("b") or [""])[0]))
                    if len(parts) == 2:
                        return self._json(200, {"session": mgr.get(parts[1])})
                if parts == ["projects"]:
                    return self._json(200, {"projects": self._projects_with_sessions()})
                if parts == ["chat-folders"]:
                    return self._json(200, {"folders": self._chat_folders().list()})
                if parts == ["runs"]:
                    return self._json(200, self._agent_runner().view())
                if len(parts) == 3 and parts[0] == "runs" and parts[2] == "log":
                    lines = int((parse_qs(urlsplit(self.path).query).get("lines", ["300"])[0]) or 300)
                    return self._json(200, self._agent_runner().log(parts[1], lines))
                if len(parts) == 3 and parts[0] == "runs" and parts[2] == "checkpoints":
                    return self._json(200, {"checkpoints": self._agent_runner().checkpoints(parts[1])})
                if parts == ["checkpoint-mode"]:
                    return self._json(200, checkpoints_api.mode_view())
                if parts == ["approvals"]:
                    return self._json(200, _APPROVALS.view())
                if len(parts) == 2 and parts[0] == "approvals":
                    item = _APPROVALS.get(parts[1])
                    if item is None:
                        return self._json(404, {"error": {"message": "That request is not there any more."}})
                    return self._json(200, {"status": item["status"]})
            except TargetError as e:
                return self._json(404, {"error": {"type": "target", "message": str(e), "code": e.code}})
            except RunError as e:
                return self._json(404, {"error": {"type": "agent", "message": str(e), "code": e.code}})
            except ValueError as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        @staticmethod
        def _notes_answer(req) -> "bool | None":
            """The person's answer about the notes of what they delete: true, false, or None when they were not asked."""
            notes = req.get("notes") if isinstance(req, dict) else None
            if notes is not None and not isinstance(notes, bool):
                raise ValueError("notes: true or false")
            return notes

        def _agent_post(self, path):
            if not self._local_or_device():
                self._discard_body()
                return self._json(403, {"error": {"type": "forbidden", "message": "the agent can be used only from the PC the server runs on"}})
            parts = path[len("/api/agent/"):].split("/")
            try:
                req = json_request(self._body() or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if parts[0] == "traces":
                    return self._traces_post(parts, req)
                if parts[0] == "deliveries" and len(parts) == 3 and parts[2] in ("retry", "dismiss"):
                    mgr = self._agent_sessions()
                    return self._json(200, {"delivery": (mgr.retry_delivery if parts[2] == "retry" else mgr.dismiss_delivery)(parts[1])})
                if parts == ["sessions"] or parts == ["runs"]:
                    if not self._phone_limits(req.get("mode", "default"), req.get("allow"), req):
                        return
                if len(parts) == 3 and parts[:1] == ["sessions"] and parts[2] == "mode" and not self._phone_limits(req.get("mode")):
                    return
                if parts == ["place", "forget"]:
                    self._agent_sessions().forget_place()
                    return self._json(200, {"forgotten": True})
                if parts == ["skill-param"]:
                    return self._json(200, self._agent_sessions().skill_param(req.get("action"), req.get("spec"), req.get("known")))
                if len(parts) == 2 and parts[0] == "plan-skill" and parts[1] in ("propose", "fill", "chat", "script"):
                    return self._plan_skill(parts[1], req)
                if parts == ["editor"]:
                    return self._json(200, tab_editor.instruct(self._agent_sessions(), req.get("kind"), req.get("target"), req.get("instruction")))
                if parts == ["projects"]:
                    return self._json(200, {"project": self._projects().add(req.get("path"))})
                if parts == ["projects", "remove"]:
                    project_path = req.get("path")
                    deleted = self._agent_sessions().delete_project_sessions(project_path, self._notes_answer(req))
                    self._projects().clear_sessions_dir(project_path)
                    return self._json(200, {"removed": self._projects().remove(project_path), "deleted_sessions": deleted})
                if parts == ["projects", "rename"]:
                    try:
                        return self._json(200, {"project": self._projects().rename(req.get("path"), req.get("name"))})
                    except ValueError as e:
                        return self._json(400, {"error": {"message": str(e)}})
                if parts == ["chat-folders"] or (len(parts) == 2 and parts[0] == "chat-folders" and parts[1] in ("rename", "remove")):
                    try:
                        if parts == ["chat-folders"]:
                            return self._json(200, {"folder": self._chat_folders().add(req.get("name"))})
                        if parts[1] == "rename":
                            return self._json(200, {"folder": self._chat_folders().rename(req.get("id"), req.get("name"))})
                        folder_id = req.get("id")
                        mgr = self._agent_sessions()
                        deleted = mgr.delete_chat_folder_sessions(folder_id, self._notes_answer(req))
                        shutil.rmtree(mgr.chat_folder_dir(folder_id), ignore_errors=True)
                        return self._json(200, {"removed": self._chat_folders().remove(folder_id), "deleted_sessions": deleted})
                    except FolderError as e:
                        return self._json(400, {"error": {"message": str(e)}})
                if parts[0] == "sessions":
                    mgr = self._agent_sessions()
                    channel = self._channel()
                    if channel and parts == ["sessions"] and req.get("mode", "default") in permission_level.LEVELS:      # an unknown mode is refused by the manager
                        req["mode"] = permission_levels().for_request(channel, req.get("mode"))
                    if channel and len(parts) == 3 and parts[2] == "mode" and req.get("mode") in permission_level.LEVELS:
                        permission_levels().for_request(channel, req["mode"])
                    if channel and len(parts) == 3 and parts[2] == "compare" and isinstance(req.get("variants"), list):
                        for variant in req["variants"]:
                            if isinstance(variant, dict) and variant.get("mode") in permission_level.LEVELS:
                                permission_levels().for_request(channel, variant["mode"])
                    if channel and len(parts) == 3 and parts[2] == "send":
                        own = channel != "chat" and mgr.get(parts[1]).get("channel") == channel
                        mgr.hold_level(parts[1], permission_levels().get(channel), follow=own)
                    if parts == ["sessions", "volatile", "ping"]:
                        return self._json(200, mgr.volatile_ping(req.get("window")))
                    if parts == ["sessions", "volatile", "end"]:
                        return self._json(200, mgr.volatile_end(req.get("window")))
                    if parts == ["sessions"] and req.get("origin") == "terminal":          # `tadamoo` in a folder: a conversation with a name of its own that stays, listed with the folder
                        if not str(req.get("title") or "").strip():
                            req = {**req, "title": mgr.fresh_name()}
                        self._projects().add(req.get("workspace"))
                    if parts == ["sessions"]:
                        return self._json(200, {"session": mgr.create(req.get("workspace"), req.get("mode", "default"), req.get("allow"),
                                                                      req.get("ask_only") is True, req.get("title", ""),
                                                                      req.get("max_turns"),
                                                                      req.get("context_patterns"), req.get("context_policy"),
                                                                      req.get("context_threshold"), req.get("end_turn_bias"),
                                                                      req.get("worktree", "auto"), req.get("effort"),
                                                                      req.get("images", ""), req.get("charts", ""),
                                                                      req.get("unattended") is True, req.get("role", "general"), req.get("private") is True,
                                                                      req.get("alias", ""), req.get("cross_commands"), req.get("parent", ""), req.get("rules"),
                                                                      req.get("budget_day_tokens"), req.get("persona", ""), channel or "chat", req.get("knowledge"),
                                                                      req.get("council") is True, req.get("inference"), req.get("folder_id", ""),
                                                                      volatile=req.get("volatile") is True, window=req.get("window", ""))})
                    if len(parts) == 4 and parts[2] == "copy" and parts[3] == "apply":
                        return self._json(200, mgr.copy_apply(parts[1], req.get("paths")))
                    if len(parts) == 4 and parts[2] == "copy" and parts[3] == "discard":
                        return self._json(200, {"session": mgr.copy_discard(parts[1])})
                    if len(parts) == 3 and parts[2] == "back":
                        return self._json(200, {"session": mgr.go_back(parts[1], req.get("turn"))})
                    if len(parts) == 3 and parts[2] == "compare":
                        return self._json(200, {"compare": mgr.compare_start(parts[1], req.get("turn"), req.get("variants"))})
                    if len(parts) == 3 and parts[2] == "branch":
                        return self._json(200, {"session": mgr.branch(parts[1], req.get("turn"))})
                    # --- conversation nodes: begin ---
                    if parts == ["sessions", "merge"]:
                        return self._json(200, {"session": mgr.merge(req.get("a"), req.get("b"), req.get("instruction", ""))})
                    # --- conversation nodes: end ---
                    if len(parts) >= 3 and parts[2] == "targets":
                        return self._json(200, self._targets().post_route(parts[1], parts[3:], req))
                    if len(parts) == 3 and parts[2] == "deliver":
                        sender = mgr.sender_of(self.headers.get(TOKEN_HEADER))
                        if sender is None:                                  # only a conversation's own process presents the token the manager gave it
                            return self._json(403, {"error": {"type": "forbidden", "code": "not_a_conversation", "message": "only a conversation can send a message to another"}})
                        return self._json(200, mgr.send_peer(sender, parts[1], str(req.get("kind") or "info"), req.get("text") if req.get("text") is not None else req.get("message"), str(req.get("task_ref") or "")))
                    if len(parts) == 3 and parts[2] == "alias":
                        return self._json(200, {"session": mgr.set_alias(parts[1], req.get("alias"))})
                    if len(parts) == 3 and parts[2] == "cross-commands":
                        return self._json(200, {"session": mgr.set_cross_commands(parts[1], req.get("senders"))})
                    if len(parts) == 3 and parts[2] == "budget":
                        return self._json(200, {"session": mgr.set_budget(parts[1], req.get("budget_day_tokens"))})
                    if len(parts) == 3 and parts[2] == "send":
                        return self._json(200, mgr.send(parts[1], req.get("text"), req.get("attachments"), req.get("place"), req.get("optimize"), self._reader(), req.get("mentions"), self._address(), req.get("terminal")))
                    if len(parts) == 3 and parts[2] in ("promote", "drop"):
                        return self._json(200, {"session": getattr(mgr, parts[2])(parts[1], req.get("turn"))})
                    if len(parts) == 3 and parts[2] == "mod-press":
                        return self._json(200, mgr.mod_press(parts[1], req.get("key"), req.get("value")))
                    if len(parts) == 3 and parts[2] == "mods":
                        return self._json(200, {"session": mgr.set_mods(parts[1], req.get("mods"))})
                    if len(parts) == 3 and parts[2] == "answer":
                        return self._json(200, {"session": mgr.answer(parts[1], req.get("ask"), req.get("value"))})
                    if len(parts) == 3 and parts[2] == "mode":
                        return self._json(200, {"session": mgr.set_mode(parts[1], req.get("mode"))})
                    if len(parts) == 3 and parts[2] == "role":
                        return self._json(200, {"session": mgr.set_role(parts[1], req.get("role"))})
                    if len(parts) == 4 and parts[2] == "checkpoints" and parts[3] == "restore":
                        return self._json(200, checkpoints_api.restore(mgr.get(parts[1]), req.get("checkpoint")))
                    if len(parts) == 4 and parts[2] == "checkpoints" and parts[3] == "delete":
                        return self._json(200, checkpoints_api.delete(mgr.get(parts[1]), req.get("checkpoint"), req.get("all") is True))
                    if len(parts) == 3 and parts[2] == "effort":
                        return self._json(200, {"session": mgr.set_effort(parts[1], req.get("level", ""))})
                    if len(parts) == 3 and parts[2] == "inference":
                        return self._json(200, {"session": mgr.set_inference(parts[1], req.get("settings"))})
                    if len(parts) == 3 and parts[2] == "settings":
                        return self._json(200, {"session": mgr.set_settings(parts[1], req.get("max_turns"), req.get("end_turn_bias"),
                                                                           **{k: req[k] for k in ("temperature", "max_tokens") if k in req})})
                    if len(parts) == 3 and parts[2] == "visuals":
                        return self._json(200, {"session": mgr.set_visuals(parts[1], req.get("images", ""), req.get("charts", ""))})
                    if len(parts) == 3 and parts[2] == "persona":
                        return self._json(200, {"session": mgr.set_persona(parts[1], req.get("persona", ""))})
                    if len(parts) == 3 and parts[2] == "knowledge":
                        action = next((a for a in ("attach", "detach", "clear") if a in req), "")
                        return self._json(200, mgr.set_knowledge(parts[1], action, req.get(action) if action != "clear" else ""))
                    if len(parts) == 3 and parts[2] == "council":
                        return self._json(200, {"session": mgr.set_council(parts[1], req.get("on"))})
                    if len(parts) == 3 and parts[2] == "telegram":
                        if not settings.is_loopback(self.client_address[0]):
                            return self._json(403, {"error": {"type": "forbidden", "message": "a conversation is moved to Telegram only from the PC the server runs on"}})
                        try:
                            return self._json(200, {"session": self._telegram().move(parts[1], req.get("chat"))})
                        except TelegramServiceError as e:
                            return self._json(e.status, {"error": {"type": "telegram", "code": e.code, "message": str(e)}})
                    if len(parts) == 3 and parts[2] == "rename":
                        return self._json(200, {"session": mgr.rename(parts[1], req.get("title"))})
                    if len(parts) == 3 and parts[2] == "skill-propose":
                        return self._json(200, mgr.skill_propose(parts[1], req.get("turns")))
                    if len(parts) == 3 and parts[2] == "skill-script":
                        return self._json(200, mgr.skill_script(parts[1], req.get("turns"), req.get("name"), req.get("description"), req.get("params")))
                    if len(parts) == 3 and parts[2] == "skill":
                        return self._json(200, mgr.run_skill(parts[1], req.get("slug"), req.get("values")))
                    if len(parts) == 3 and parts[2] == "favorite":
                        return self._json(200, {"session": mgr.favorite(parts[1], req.get("favorite"))})
                    if len(parts) == 3 and parts[2] == "private":
                        return self._json(200, {"session": mgr.set_private(parts[1], req.get("private"))})
                    if len(parts) == 3 and parts[2] == "forget":
                        if not settings.is_loopback(self.client_address[0]):
                            return self._json(403, {"error": {"type": "forbidden", "message": "conversations are forgotten only from the PC the server runs on"}})
                        return self._json(200, mgr.forget(parts[1]))
                    if len(parts) == 3 and parts[2] == "delete":
                        return self._json(200, mgr.delete(parts[1], self._notes_answer(req)))
                    if len(parts) == 3 and parts[2] == "command":
                        return self._json(200, mgr.slash(parts[1], req.get("name"), req.get("args", "")))
                    if len(parts) == 3 and parts[2] == "cli-command":
                        return self._json(200, self._cli_commands().run(parts[1], req.get("line"), req.get("lang") or "it"))
                    if len(parts) == 3 and parts[2] == "app":
                        return self._json(200, mgr.app_call(parts[1], req.get("op"), req.get("params")))
                    if len(parts) == 3 and parts[2] == "cancel":
                        return self._json(200, {"session": mgr.cancel(parts[1])})
                    if len(parts) == 3 and parts[2] == "resume":
                        return self._json(200, {"session": mgr.resume(parts[1])})
                    if len(parts) == 3 and parts[2] == "close":
                        return self._json(200, {"session": mgr.close(parts[1])})
                if parts == ["runs"]:
                    run = self._agent_runner().start(req.get("workspace"), req.get("goal"), req.get("mode", "auto"), req.get("allow"),
                                                     req.get("max_turns", -1))
                    return self._json(200, {"run": run})
                if len(parts) == 3 and parts[0] == "runs" and parts[2] == "stop":
                    return self._json(200, {"run": self._agent_runner().stop(parts[1])})
                if parts == ["checkpoint-mode"]:
                    return self._json(200, checkpoints_api.set_mode(req.get("mode", "")))
                if len(parts) == 3 and parts[0] == "runs" and parts[2] == "rewind":
                    return self._json(200, self._agent_runner().rewind(parts[1], req.get("checkpoint")))
                if parts == ["approvals"]:
                    return self._json(200, _APPROVALS.request(req.get("run", ""), req.get("tool"), req.get("arguments", {}), req.get("effect", "")))
                if len(parts) == 2 and parts[0] == "approvals":
                    if req.get("decision") not in ("approve", "deny"):
                        raise ValueError('decision must be "approve" or "deny"')
                    return self._json(200, {"approval": _APPROVALS.decide(parts[1], req["decision"] == "approve")})
            except PermissionLevelError as e:
                return self._json(403 if e.code == "level_above_channel" else 400, {"error": {"type": "forbidden" if e.code == "level_above_channel" else "agent", "message": str(e), "code": e.code}})
            except RunBusy as e:
                return self._json(409, {"error": {"type": "agent", "message": str(e), "code": e.code}})
            except NotesAsked as e:                                   # nothing was deleted: the client asks the person and sends `notes`
                return self._json(409, {"error": {"type": "agent", "message": str(e), "code": e.code, "notes": e.count}})
            except TargetError as e:
                return self._json(404 if e.code == "gone" else 409 if e.code in ("busy", "not_running", "closed", "running", "achieved") else 400,
                                  {"error": {"type": "target", "message": str(e), "code": e.code}})
            except RunError as e:
                return self._json(409 if e.code in ("not_running", "gone", "needs_yes", "no_checkpoint", "not_blocked", "closed", "not_asking", "asking", "busy", "copy_conflict", "alias_taken", "not_dead",
                                   "too_deep", "too_many_children") else 400,
                                  {"error": {"type": "agent", "message": str(e), "code": e.code}})
            except ApprovalError as e:
                return self._json(409 if "already" in str(e) or "not there" in str(e) else 400,
                                  {"error": {"type": "agent", "message": str(e), "code": "approval"}})
            except BadBody as e:
                return self._json(e.status, {"error": {"message": str(e)}})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": {"message": str(e)}})
            self._json(404, {"error": {"message": "not found"}})

        # -- traces of the conversations (serve/traces_api.py): list, masked export, audit ledger, replay -----------

        def _traces_get(self, parts):
            """GET /api/agent/traces, /traces/<id>/audit?limit=<n>, /traces/<id>/export (a JSONL file with secrets masked)."""
            mgr = self._agent_sessions()
            if parts == ["traces"]:
                return self._json(200, traces_api.listing(mgr))
            if len(parts) == 3 and parts[2] == "audit":
                return self._json(200, traces_api.audit(mgr, parts[1], parse_qs(urlsplit(self.path).query).get("limit", [""])[0]))
            if len(parts) == 3 and parts[2] == "export":
                body, name = traces_api.export(mgr, parts[1])
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)
                return
            self._json(404, {"error": {"message": "not found"}})

        def _traces_post(self, parts, req):
            """POST /api/agent/traces/<id>/replay {mode, results}: the conversation again with the recorded answers; nothing runs."""
            if len(parts) == 3 and parts[2] == "replay":
                return self._json(200, traces_api.replay(self._agent_sessions(), parts[1], req.get("mode", "default"), req.get("results") is True))
            self._json(404, {"error": {"message": "not found"}})

        def _plans_get(self, path):
            try:
                service = self._plan_service()
                if path == "/api/planner/settings":
                    return self._json(200, service.settings())
                query = parse_qs(urlsplit(self.path).query)
                if path == "/api/plans":
                    return self._json(200, {"plans": service.list(archived=query.get("archived", ["0"])[0] == "1")})
                if path == "/api/plans/telemetry":
                    return self._json(200, service.telemetry())
                if path == "/api/plans/human":
                    return self._json(200, {"requests": service.human_requests()})
                parts = path[len("/api/plans/"):].split("/")
                plan_id, action = parts[0], (parts[1] if len(parts) > 1 else "")
                after = int(query.get("after", ["0"])[0] or 0)
                if action == "":
                    return self._json(200, service.snapshot(plan_id))
                if action == "mermaid":
                    from tadamoo.planner.mermaid import to_mermaid
                    return self._json(200, {"mermaid": to_mermaid(service.snapshot(plan_id)["plan"])})
                if action == "alignment":
                    return self._json(200, service.alignment(plan_id))
                if action == "parameters":
                    return self._json(200, service.parameters(plan_id))
                if action == "events":
                    events = service.events_since(plan_id, after)
                    return self._json(200, {"events": events, "seq": events[-1]["seq"] if events else after})
                if action == "stream":
                    return self._plan_stream(service, plan_id, after)
                self._json(404, {"error": {"message": "not found"}})
            except (KeyError, ValueError, plans_mod.PlannerUnavailable) as exc:
                self._plan_error(exc)

        def _plan_stream(self, service, plan_id, after):
            """Server-sent events of one plan: what happened since `after`, then everything as it happens."""
            import queue
            bridge = service.bridge(plan_id)
            inbox = queue.Queue()
            unsubscribe = bridge.subscribe(inbox.put)           # subscribe first so nothing falls between backlog and live
            try:
                self._sse()
                last = after

                def send(event):
                    self.wfile.write(f"id: {event['seq']}\nevent: {event['type']}\ndata: "
                                     f"{json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()

                for event in bridge.events_since(after):
                    send(event)
                    last = event["seq"]
                while True:
                    try:
                        event = inbox.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if event["seq"] > last:
                        send(event)
                        last = event["seq"]
            except (BrokenPipeError, ConnectionError, OSError):
                pass                                            # the viewer went away
            finally:
                unsubscribe()

        def _plans_post(self, path):
            try:
                service = self._plan_service()
                req = json_request(self._body(1 << 20) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("send a JSON object")
                if path == "/api/planner/settings":
                    if not settings.is_loopback(self.client_address[0]):
                        return self._json(403, {"error": {"type": "forbidden",
                                                          "message": "planner settings can be changed only from this PC"}})
                    return self._json(200, service.update_settings(req))
                if path == "/api/plans":
                    return self._json(201, service.create(req))
                if path == "/api/plans/events":
                    return self._json(200, service.ingest(req))
                if path == "/api/plans/inner":
                    return self._json(200, service.record_inner(req.get("step"), req.get("result"), str(req.get("session") or ""), str(req.get("plan_id") or ""), str(req.get("node_id") or ""), req.get("undo") is True))
                parts = path[len("/api/plans/"):].split("/")
                plan_id, action = parts[0], (parts[1] if len(parts) > 1 else "")
                if action == "events":
                    result = service.handle_event(plan_id, req)
                    if result.get("ok") and _SESSIONS is not None and "inference" in ((req.get("changes") or {}).get("profile") or {}):
                        _SESSIONS.profile_changed()                       # the conversations that carry this plan out read its settings again
                    return self._json(200 if result.get("ok") else 400, result)
                if action in ("parameters", "start", "stop"):
                    kind = {"parameters": "plan:parameters", "start": "plan:start_plan", "stop": "plan:stop_plan"}[action]
                    result = service.handle_event(plan_id, {**req, "type": kind})
                    return self._json(200 if result.get("ok") else 400, result)
                if action == "alignment":
                    return self._json(200, service.alignment(plan_id, model=req.get("model") is True))
                if action == "triage":
                    return self._json(200, service.triage(plan_id, req.get("events"), bool(req.get("replan"))))
                if action == "archive":
                    return self._json(200, service.archive(plan_id, service._actor(req)))
                if action == "restore":
                    return self._json(200, service.restore(plan_id, service._actor(req)))
                if action == "duplicate":
                    return self._json(201, service.duplicate(plan_id, service._actor(req), req.get("title")))
                if action == "pause":
                    return self._json(200, service.set_paused(plan_id, service._actor(req), True))
                if action == "resume":
                    return self._json(200, service.set_paused(plan_id, service._actor(req), False))
                if action == "schedule":
                    return self._json(200, service.set_schedule(plan_id, service._actor(req), req.get("schedule") or {}))
                if action == "schedule_remove":
                    return self._json(200, service.remove_schedule(plan_id, service._actor(req)))
                if action == "delete":
                    if not service.delete(plan_id):
                        raise KeyError(plan_id)
                    return self._json(200, {"deleted": plan_id})
                self._json(404, {"error": {"message": "not found"}})
            except json.JSONDecodeError as exc:
                self._json(400, {"error": {"message": f"invalid JSON: {exc.msg}"}})
            except (KeyError, ValueError, BadBody, plans_mod.PlannerUnavailable) as exc:
                self._plan_error(exc)

        def _sse(self):
            if self.sse_open:
                return
            self.sse_open = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")   # proxies pass each event at once
            self._cors()
            self.end_headers()

        def _completions(self, req):
            """OpenAI's POST /v1/completions, straight to the loaded model: the raw prompt continues as the model writes
            it - no chat template, no thinking, no tools, no agent. `suffix` is read after the prompt (an infill) and the
            reply holds the completion alone, or the prompt, the completion and the suffix with `echo`. `stop` strings
            end it and are left out of it; `grammar` or `grammar_schema` holds it to a GBNF grammar (--gbnf-grammar on)."""
            prompt = req.get("prompt")
            if isinstance(prompt, list):
                if not all(isinstance(x, str) for x in prompt):
                    raise ValueError("prompt: a string or a list of strings (one completion; a list of one is taken)")
                if len(prompt) != 1:
                    raise ValueError("prompt: a list names exactly one prompt (n is not supported)")
                prompt = prompt[0]
            if not isinstance(prompt, str):
                raise ValueError("prompt: a string or a list of strings")
            checked_n(req)
            suffix = req.get("suffix")
            if suffix is not None and not isinstance(suffix, str):
                raise ValueError("suffix: a string")
            prompt, suffix = replace_surrogates(prompt), replace_surrogates(suffix) if suffix else suffix
            echo = bool(req.get("echo"))
            asked = req.get("max_tokens", req.get("max_completion_tokens")) or 0
            if isinstance(asked, bool) or not isinstance(asked, int) or asked < -1:
                raise ValueError("max_tokens: a whole number (0 or -1: the rest of the context)")
            stop_strings(req)                                 # a bad stop is a 400 before streaming
            checked_sampling(req)                             # likewise a sampling value out of range
            self._take_turn(bool(req.get("stream")), prompt=prompt)
            svc.load()
            req[BIAS_KEY] = checked_bias(req, svc.engine)     # a bad logit_bias is a 400 before streaming
            spec = self._request_grammar(req)
            if spec is not None:
                req[GRAMMAR_KEY] = dict(spec, think=False)    # held from the first generated token
            self._open_live("cmpl-" + uuid.uuid4().hex[:24], req)
            ctx = svc.engine.max_context or getattr(svc.engine, "known_ctx", 0)
            unset = asked <= 0
            max_new = (max(0, ctx - CTX_SLACK) if ctx else 4096) if unset else asked
            text = PromptText(svc.tok, prompt + suffix if suffix else prompt, (), tail=suffix or "", clip=unset or svc.fit_max_tokens)
            text.max_new = max_new
            cancel = self._client_cancel()

            def pieces():
                written = []
                with closing(svc.run_raw(text, max_new, req, cancel, session=self._session_id(req), live=self.live,
                                         pin_session=self._pin_session())) as inference:
                    for kind, x in inference:
                        if kind == "piece":
                            written.append(x)
                            yield x, None
                        elif kind == "ping":
                            yield None, None
                        elif kind == "done":
                            yield None, (x, "".join(written))

            def usage(d):
                return {"prompt_tokens": d["prompt_tokens"], "completion_tokens": d["completion_tokens"],
                        "total_tokens": d["prompt_tokens"] + d["completion_tokens"]}

            def chunk(piece, finish=None):
                return {"id": self.live.id, "object": "text_completion.chunk", "created": int(time.time()), "model": svc.model,
                        "choices": [{"index": 0, "text": piece or "", "finish_reason": finish}]}

            if not req.get("stream"):
                tail = None
                for _piece, done in pieces():
                    if done is not None:
                        tail = done
                d, full = tail
                body = prompt + full + suffix if echo and suffix else (prompt + full if echo else full)
                return self._json(200, {"id": self.live.id, "object": "text_completion", "created": int(time.time()),
                                        "model": svc.model,
                                        "choices": [{"index": 0, "text": body, "finish_reason": finish_reason(d["finish"]),
                                                     "stop_reason": d.get("stop_sequence")}],
                                        "usage": usage(d)})
            raw_gen = pieces()
            stream_gen = primed(raw_gen, text)                # a prompt over the context is refused before the stream's headers go out
            head = prompt if echo else ""                     # with echo the prompt leads the stream and the suffix closes it
            close = suffix if echo and suffix else ""
            try:
                self._sse()
                for piece, done in stream_gen:
                    if piece:
                        self.wfile.write(b"data: " + json.dumps(chunk(head + piece)).encode() + b"\n\n")
                        head = ""
                    elif done is not None:
                        d, _full = done
                        last = chunk(head + close, finish=finish_reason(d["finish"]))
                        last["choices"][0]["stop_reason"] = d.get("stop_sequence")
                        last["usage"] = usage(d)
                        self.wfile.write(b"data: " + json.dumps(last).encode() + b"\n\n")
                        self.wfile.write(b"data: [DONE]\n\n")
                    else:
                        self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
            except (ClientGone, OSError):
                cancel.set()
            finally:
                try:
                    stream_gen.close()
                finally:
                    raw_gen.close()

        def _openai(self, req):
            if req.get("long_answer"):
                return self._openai_long(req)
            messages, tools, kw = svc.dialect.openai_to_messages(req)
            session = self._session_id(req)
            prompt_tools, tools, force = svc.chat_tools(req.get("tool_choice"), tools, req.get("tools"))   # a bad choice is a 400 before streaming
            check_format(req.get("response_format"))
            kw.update(svc.dialect.format_kwargs(req.get("response_format")))
            checked_return_progress(req)                      # a return_progress that is not a boolean is a 400 before streaming
            retries = structured_retries(req)                 # 0: the engine's grammar alone; tries only when a request asks
            validator = json_validator(req.get("response_format")) if retries else None
            trace = self.trace
            svc.require_grammar(req.get("response_format"))
            if check_format(req.get("response_format")):
                req["relaxed_drafting"] = False                # JSON output is sampled exactly
            add_end_turn(req, svc.tok.encode(IM_END, parse_special=True))
            req[GRAMMAR_KEY] = self._explicit_grammar(req, svc.grammar_for(tools, req.get("tool_choice"), req.get("tools"),
                                                                           req.get("response_format"), req.get("parallel_tool_calls") is not False), tools)
            asked = int(req.get("max_completion_tokens") or req.get("max_tokens") or 0)   # 0/-1: the rest of the context
            checked_n(req)                                    # one choice per request: n of 2 is a 400, not a shorter reply
            svc.reasoning_budget(req)                         # a bad value is a 400 before streaming
            checked_sampling(req)                             # likewise a sampling value out of range
            svc.answer_cap(req)                               # likewise a bad answer cap
            stop_strings(req)                                 # likewise a bad stop
            check_cache_slot(req)                             # likewise a bad cache_slot
            req[LOGPROBS_KEY] = checked_logprobs(req)         # and a bad logprobs / top_logprobs
            include_usage = checked_stream_options(req)       # and a stream_options that is not an object
            self._open_live("chatcmpl-" + uuid.uuid4().hex[:24], req, session)
            self._take_turn(bool(req.get("stream")), messages=messages, forced=bool(force))
            svc.load()
            req[BIAS_KEY] = checked_bias(req, svc.engine)     # a bad logit_bias is a 400 before streaming
            kw, commit_date = self._session_date_kw(kw, req, session)
            ids, thinking, max_new = svc.prepare(messages, prompt_tools, kw, asked, force=force)
            _debug_req("openai", req, messages, tools, max_new, thinking, len(ids))
            cancel = self._client_cancel()
            generation = captured = None
            if validator is None:
                generation = openai_chunks(svc, req, ids, thinking, tools, max_new, cancel, force=force,
                                           session=session, live=self.live, include_usage=include_usage,
                                           pin_session=self._pin_session(), on_taken=commit_date)
                captured = svc.monitor.capture(generation, "openai")
                chunks = primed(captured, ids)
            else:                                             # validated, and tried again with the error fed back
                def start(feedback):
                    if trace is not None:
                        trace.attempt = (trace.attempt or 0) + 1
                    if feedback is None:
                        return primed(openai_chunks(svc, req, ids, thinking, tools, max_new, cancel, force=force,
                                          session=session, live=self.live, include_usage=include_usage,
                                          pin_session=self._pin_session(), on_taken=commit_date), ids)
                    again = retry_messages(messages, *feedback)
                    ids2, thinking2, max_new2 = svc.prepare(again, prompt_tools, kw, asked, force=force)
                    return primed(openai_chunks(svc, req, ids2, thinking2, tools, max_new2, cancel, force=force,
                                          session=session, live=self.live, include_usage=include_usage,
                                          pin_session=self._pin_session(), on_taken=commit_date), ids2)
                chunks = structured_retry_chunks(start, validator, retries, trace.note if trace is not None else None,
                                                 constrained=bool(req.get(GRAMMAR_KEY)))
            with ExitStack() as held:                          # every layer is closed, whatever ended the answer
                for layer in (generation, captured, chunks):
                    if layer is not None:
                        held.callback(layer.close)
                if req.get("stream"):
                    return self._send_chunks(chunks, cancel)
                result = openai_collect(chunks)
            self._json(200, result)                           # after the layers are closed

        def _openai_long(self, req):
            """A chat completion with `long_answer`: written in segments (tadamoo/longform.py), answered as the others are."""
            spec, system, prior = long_request(req)
            self._take_turn(bool(req.get("stream")))
            svc.load()
            cancel = self._client_cancel()
            with closing(long_answer_chunks(svc, req, spec, system, prior, cancel)) as chunks:
                if not req.get("stream"):
                    return self._json(200, long_collect(chunks))
                self._send_chunks(chunks, cancel)

        def _send_chunks(self, chunks, cancel):
            """The chunks of a streamed chat completion as server-sent events; an error after the start is told in the stream."""
            try:
                self._sse()
            except OSError:
                cancel.set()                                 # client left: stop the engine
                self._left()
                return
            more = getattr(svc.engine, "has_buffered_token", None)
            try:
                for c in chunks:
                    if c is None:
                        self.wfile.write(b": keep-alive\n\n")      # SSE comment
                    else:
                        self.wfile.write(b"data: " + json_bytes(c) + b"\n\n")
                    if c is None or more is None or not more():
                        self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except OSError:
                cancel.set()                                 # client left: stop the engine
                self._left()
            except EngineDied as e:                          # mid-stream
                err = {"error": {"type": "server_error", "message": f"{e}; the next request restarts it"}}
                self._stream_failed(err, b"data: " + json_bytes(err) + b"\n\ndata: [DONE]\n\n", 503)
            except StructuredOutputError as e:
                err = {"error": {"type": "structured_output_failed", "code": "structured_output_failed", "message": str(e)}}
                self._stream_failed(err, b"data: " + json_bytes(err) + b"\n\ndata: [DONE]\n\n")
            except ValueError as e:                          # engine ERR after the stream started: no 400 now
                err = {"error": {"type": "server_error", "message": str(e)}}
                self._stream_failed(err, b"data: " + json_bytes(err) + b"\n\ndata: [DONE]\n\n")

        def _left(self) -> None:
            """The client closed the connection while the answer was being sent."""
            if self.trace is not None:
                self.trace.cancel("the client closed the connection")

        def _stream_failed(self, body: dict, wire: bytes, status: int = 500) -> None:
            """An error after the stream started: told to the client in the stream, and to the request log."""
            svc.monitor.json(status, body)
            if self.trace is not None:
                self.trace.error_body(None, body)
            self.wfile.write(wire)
            self.wfile.flush()

        def _responses(self, req):
            """POST /v1/responses (serve/api/responses.py); after the stream starts, errors are response.failed."""
            try:
                ids, thinking, tools, max_new, asm, req, force, session, commit = self._responses_prepare(req)
            except ResponsesError as e:
                return self._json(e.status, e.body())
            except ModelBusy as e:
                return self._json(409, responses_error_body(str(e), "server_error", code="model_busy"))
            except (GpuBusy, EngineStarting, EngineStuck, EngineDied) as e:
                return self._json(503, responses_error_body(str(e), "server_error", code="server_error"))
            cancel = self._client_cancel()

            def events():
                yield from asm.start()
                done = None
                with closing(svc.run(ids, thinking, tools, max_new, req, cancel, force=force,
                                     session=session, live=self.live,
                                     pin_session=self._pin_session(), on_taken=commit)) as inference:
                    for kind, x in inference:
                        if kind == "ping":
                            yield None
                        elif kind == "event":
                            yield from asm.feed(x)
                        elif kind == "logprobs":
                            asm.logprob(*x)
                        elif kind == "done":
                            done = x
                if done is not None and done["finish"] != "cancel" and not cancel.is_set():
                    yield from asm.finish(done)
            generation = events()
            try:
                items = primed(svc.monitor.capture(generation, "responses"), ids)
            except EngineError:
                raise
            except ValueError as e:                          # too long for the context: found when the engine counted
                err = ResponsesError(str(e), "input", "context_length_exceeded" if "context" in str(e) else None)
                return self._json(err.status, err.body())
            if not req.get("stream"):
                try:
                    result = responses_api.collect(items)
                except EngineDied as e:
                    return self._json(503, responses_error_body(f"{e}; the next request restarts it", "server_error",
                                                                code="server_error"))
                except EngineError as e:                     # the engine failed
                    return self._json(500, responses_error_body(str(e), "server_error", code="server_error"))
                except ValueError as e:                      # the engine refused the request
                    err = ResponsesError(str(e), "input", "context_length_exceeded" if "context" in str(e) else None)
                    return self._json(err.status, err.body())
                return self._json(200, result)
            last = time.monotonic()

            def send(e):
                self.wfile.write(f"event: {e['type']}\n".encode() + b"data: " +
                                 json_bytes(e) + b"\n\n")

            try:
                self._sse()
                more = getattr(svc.engine, "has_buffered_token", None)
                for e in items:
                    if e is None:
                        # clients' idle timers count events, not SSE comments: send in_progress every 15 s
                        if time.monotonic() - last >= 15:
                            send(asm.in_progress())
                            last = time.monotonic()
                        else:
                            self.wfile.write(b": keep-alive\n\n")
                    else:
                        send(e)
                        last = time.monotonic()
                    if e is None or more is None or not more():
                        self.wfile.flush()
                self.wfile.flush()
            except OSError:
                cancel.set()                                 # client left: stop the engine
                self._left()
            except EngineDied as e:                          # mid-stream: response.failed
                self._responses_failed(asm, 503, f"{e}; the next request restarts it", "server_error", send)
            except ValueError as e:                          # engine ERR after the stream started
                self._responses_failed(asm, 500, str(e), "server_error", send)
            finally:
                try:
                    items.close()
                finally:
                    generation.close()                       # a primed replay may never have started if writing the headers failed

        def _responses_failed(self, asm, status, message, code, send):
            e = asm.failed(message, code)
            svc.monitor.json(status, e["response"])          # the request log's own failure event goes out, not _json
            if self.trace is not None:
                self.trace.error(code, message)
            try:
                send(e)
                self.wfile.flush()
            except OSError:
                pass

        def _responses_prepare(self, req):
            responses_api.check_request(req)
            session = self._session_id(req)
            messages = responses_api.input_messages(req, svc.dialect.late_system)
            items = req.get("input")
            if (not getattr(svc, "foreign_compaction_noted", False) and isinstance(items, list)
                    and any(item.get("type") in responses_api.COMPACTION_ITEMS for item in items)):
                svc.foreign_compaction_noted = True
                print("[server] warning: /v1/responses skipped compaction history it cannot decode", flush=True)
            tools, names, skipped = responses_api.request_tools(req)
            tools, choice = responses_api.allowed_tool_choice(req.get("tool_choice"), tools, names)
            try:
                prompt_tools, tools, force = svc.chat_tools(choice, tools, req.get("tools"))
            except ValueError as e:
                raise ResponsesError(str(e), "tool_choice") from None
            kw = responses_api.template_kwargs(req)
            try:
                check_format(responses_api.text_format(req))
            except ValueError as e:
                raise ResponsesError(str(e).replace("response_format", "text.format"), "text.format") from None
            kw.update(svc.dialect.format_kwargs(responses_api.text_format(req)))
            try:
                svc.require_grammar(responses_api.text_format(req))
            except ValueError as e:
                raise ResponsesError(str(e).replace("response_format", "text.format"), "text.format") from None
            try:
                req[GRAMMAR_KEY] = self._explicit_grammar(req, svc.grammar_for(
                    tools, choice, req.get("tools"), responses_api.text_format(req), req.get("parallel_tool_calls") is not False), tools)
            except ValueError as e:
                raise ResponsesError(str(e), "grammar") from None
            noted = svc.__dict__.setdefault("hosted_tools_noted", set())   # once per tool (bounded)
            fresh = sorted(set(skipped) - noted)
            if fresh:
                to_log = []
                for name in fresh:
                    if name in responses_api.HOSTED_TOOLS:
                        noted.add(name)
                        to_log.append(name)
                    elif len(noted) < HOSTED_TOOLS_NOTED_MAX:
                        noted.add(name)
                        to_log.append(_clean_log_token(name))
                if to_log:
                    print(f"[server] warning: /v1/responses ignores hosted tools {', '.join(to_log)}", flush=True)
            try:
                svc.reasoning_budget(req)                    # a bad value is a 400 before streaming
            except ValueError as e:
                raise ResponsesError(str(e), "reasoning_budget_tokens") from None
            try:
                checked_sampling(req)
            except ValueError as e:
                raise ResponsesError(str(e), str(e).split(":")[0]) from None
            try:
                stop_strings(req)
            except ValueError as e:
                raise ResponsesError(str(e), "stop") from None
            try:
                check_cache_slot(req)
            except ValueError as e:
                raise ResponsesError(str(e), "cache_slot") from None
            req[LOGPROBS_KEY] = responses_api.requested_logprobs(req)
            self._open_live(responses_api.new_id("resp"), req, session)
            self._take_turn(bool(req.get("stream")), messages=messages, forced=bool(force))
            svc.load()
            kw, commit = self._session_date_kw(kw, req, session)
            try:
                ids, thinking, max_new = svc.prepare(messages, prompt_tools, kw, req.get("max_output_tokens") or 0, force=force)
            except ResponsesError:
                raise
            except ValueError as e:                          # too long for the context, or an image without vision
                raise ResponsesError(str(e), "input", "context_length_exceeded" if "context" in str(e) else None) \
                    from None
            _debug_req("responses", req, messages, tools, max_new, thinking, len(ids))
            include = req.get("include") if isinstance(req.get("include"), list) else []
            asm = responses_api.Assembler(req, svc.model, len(ids), names,
                                          "reasoning.encrypted_content" in include, rid=self.live.id)
            return ids, thinking, tools, max_new, asm, req, force, session, commit

        def _tokenize(self, req):
            """llama.cpp's /tokenize: the model's token ids for `content`, special-token text read as its token unless
            `parse_special` is false."""
            content, parse = req.get("content"), req.get("parse_special", True)
            if not isinstance(content, str):
                raise ValueError("content: a string")
            if not isinstance(parse, bool):
                raise ValueError("parse_special: true or false")
            self._json(200, {"tokens": svc.tok.encode(replace_surrogates(content), parse_special=parse)})

        def _detokenize(self, req):
            """llama.cpp's /detokenize: the text of `tokens`, a list of the model's token ids."""
            ids = req.get("tokens")
            if not isinstance(ids, list) or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in ids):
                raise ValueError("tokens: a list of token ids")
            try:
                text = svc.tok.decode(ids)
            except (IndexError, KeyError):
                raise ValueError("tokens: an id outside the model's vocabulary") from None
            self._json(200, {"content": text})

        def _apply_template(self, req):
            """llama.cpp's /apply-template: render the chat template for `messages` (and optional `tools`,
            `reasoning_effort`, `chat_template_kwargs`, etc.) without generating or taking a slot."""
            messages, tools, kw = svc.dialect.openai_to_messages(req)
            tools, _, _ = svc.chat_tools(req.get("tool_choice"), tools, req.get("tools"))
            check_format(req.get("response_format"))
            kw.update(svc.dialect.format_kwargs(req.get("response_format")))
            kw, _ = self._session_date_kw(kw, req, self._session_id(req), pin=False)
            prompt = svc.render_text(messages, tools, svc.thinking_kwargs(kw))[0]
            self._json(200, {"prompt": prompt})

        def _count_tokens(self, req):
            """Anthropic's token count: the rendered, tokenized prompt (a forced call's opening and the visual rows
            included), without generating a reply."""
            messages, tools, kw = anthropic_to_messages(req, svc.anthropic_think_unasked, svc.dialect.late_system)
            tools, _, force = svc.chat_tools(req.get("tool_choice"), tools, req.get("tools"))   # same 400 as the request itself ("none": no tools)
            stop_strings(req)                                 # same 400 as the request itself
            kw.update(svc.dialect.format_kwargs(anthropic_format(req)))   # a schema the prompt states is counted
            kw, _ = self._session_date_kw(kw, req, self._session_id(req), pin=False)
            if media := media_of(messages):
                self._take_turn()
                count = svc.count_media_tokens(messages, tools, kw, force, None, media)
            else:
                count = len(svc.encode_prompt(messages, tools, kw, force=force))
            self._json(200, {"input_tokens": count})

        def _anthropic(self, req):
            messages, tools, kw = anthropic_to_messages(req, svc.anthropic_think_unasked, svc.dialect.late_system)
            session = self._session_id(req)
            prompt_tools, tools, force = svc.chat_tools(req.get("tool_choice"), tools, req.get("tools"))   # "any" / {"type": "tool", "name": N}
            max_new = int(req.get("max_tokens") or 0)                  # 0/-1: the rest of the context
            response_format = anthropic_format(req)            # structured outputs
            kw.update(svc.dialect.format_kwargs(response_format))
            try:
                svc.require_grammar(response_format)
            except ValueError as e:
                raise ValueError(str(e).replace("response_format json_schema and json_object", "output_config.format json_schema")) from None
            choice = req.get("tool_choice")
            parallel = not (isinstance(choice, dict) and choice.get("disable_parallel_tool_use") is True)
            req[GRAMMAR_KEY] = self._explicit_grammar(req, svc.grammar_for(tools, choice, req.get("tools"), response_format, parallel), tools)
            svc.reasoning_budget(req)                         # a bad value is a 400 before streaming
            checked_sampling(req)                             # likewise a sampling value out of range
            stop_strings(req)                                 # likewise a bad stop
            check_cache_slot(req)                             # likewise a bad cache_slot
            req[LOGPROBS_KEY] = checked_logprobs(req)         # Basalt's logprobs, as Chat Completions takes them
            self._open_live("msg_" + uuid.uuid4().hex[:24], req, session)
            self._take_turn(bool(req.get("stream")), messages=messages, forced=bool(force))
            svc.load()
            kw, commit_date = self._session_date_kw(kw, req, session)
            ids, thinking, max_new = svc.prepare(messages, prompt_tools, kw, max_new, force=force)
            _debug_req("anthropic", req, messages, tools, max_new, thinking, len(ids))
            cancel = self._client_cancel()
            generation = anthropic_events(svc, req, ids, thinking, tools, max_new, cancel, force=force,
                                          session=session, live=self.live,
                                          pin_session=self._pin_session(), on_taken=commit_date)
            captured = svc.monitor.capture(generation, "anthropic")
            events = primed(captured, ids)
            with ExitStack() as held:                          # every layer is closed, whatever ended the answer
                for layer in (generation, captured, events):
                    held.callback(layer.close)
                if req.get("stream"):
                    return self._anthropic_stream(events, cancel)
                result = anthropic_collect(events)
            self._json(200, result)                           # after the layers are closed

        def _anthropic_stream(self, events, cancel):
            """The events of a streamed message as server-sent events; an error after the start is told in the stream."""
            try:
                self._sse()
            except OSError:
                cancel.set()
                self._left()
                return
            more = getattr(svc.engine, "has_buffered_token", None)
            try:
                for item in events:
                    if item is None:
                        self.wfile.write(b": keep-alive\n\n")
                    else:
                        name, e = item
                        self.wfile.write(f"event: {name}\n".encode() + b"data: " +
                                         json_bytes(e) + b"\n\n")
                    if item is None or more is None or not more():
                        self.wfile.flush()
                self.wfile.flush()
            except OSError:
                cancel.set()
                self._left()
            except EngineDied as e:                          # mid-stream: an Anthropic error event
                err = {"type": "error", "error": {"type": "api_error", "message": f"{e}; the next request restarts it"}}
                self._stream_failed(err, b"event: error\ndata: " + json_bytes(err) + b"\n\n", 503)
            except ValueError as e:                          # engine ERR after the stream started
                message = e.anthropic_text() if isinstance(e, ContextOverflow) else str(e)
                err = {"type": "error", "error": {"type": "api_error", "message": message}}
                self._stream_failed(err, b"event: error\ndata: " + json_bytes(err) + b"\n\n")

        def _sampling_from_raw(self, req, kobold: bool) -> dict:
            """The raw APIs' sampling fields into the engine's sampling dict; checked_sampling validates it.
            `kobold` adds the KoboldCpp/Horde field names (rep_pen, max_length as max_tokens elsewhere...)."""
            s = {}
            g = req.get
            for k in ("temperature", "top_p", "min_p", "top_k", "presence_penalty", "frequency_penalty",
                      "repetition_penalty", "penalty_last_n", "seed", "tfs", "typical", "top_a",
                      "xtc_threshold", "xtc_probability", "dynatemp_min", "dynatemp_max", "dynatemp_exponent",
                      "smoothing_factor", "smoothing_curve", "thinking_temperature"):
                v = g(k)
                if v is not None:
                    s[k] = v
            if kobold:
                for k_src, k_dst in (("rep_pen", "repetition_penalty"), ("rep_pen_range", "penalty_last_n"),
                                     ("sampler_seed", "seed")):
                    v = g(k_src)
                    if v is not None:
                        s[k_dst] = v
                if (not isinstance(g("rep_pen_range"), bool) and g("rep_pen_range") == 0
                        and _num(g("rep_pen")) and float(g("rep_pen")) != 1.0):
                    # koboldcpp reads a range of 0 as the whole context; the engine's cap is the window max
                    s["penalty_last_n"] = PENALTY_WINDOW_MAX
                dr = g("dynatemp_range")
                if dr is not None and _num(dr) and float(dr) > 0 and "dynatemp_min" not in s:
                    t = g("temperature")
                    if t is None or _num(t):
                        temp = 1.0 if t is None else float(t)
                        s["dynatemp_min"] = max(0.0, temp - float(dr))
                        s["dynatemp_max"] = max(0.0, temp + float(dr))
            self._check_raw_sampling(s)
            # koboldcpp's field is singular, the horde's plural; both name the same thing
            order = g("samplers_order")
            if order is None:
                order = g("sampler_order")
            checked_sampling({"mirostat": g("mirostat"), "samplers_order": order,
                              "rep_pen_slope": g("rep_pen_slope")})
            return s

        def _check_raw_sampling(self, s):
            lo, hi = s.get("dynatemp_min"), s.get("dynatemp_max")
            if _num(lo) and _num(hi) and float(lo) > float(hi):
                raise ValueError("dynatemp_min must not exceed dynatemp_max")
            checked_sampling(s)
            svc.require_more_samplers(s)

        def _completions_stream(self, req, lines):
            """POST /v1/completions/stream: a session whose input arrives as the body's lines - `req` is the first
            one (do_POST read it), `lines` the generator of the lines after, pumped into an InputStream while the
            session runs. Each chunk continues the session's context; the body's end ends the input."""
            max_new = _checked_max_tokens(req, "max_tokens", "max_completion_tokens")
            checked_n(req)                                    # a session completes one prompt, as /v1/completions
            stop = req.get("stop")
            stop_strings(req)                                 # a bad stop is a 400 before the stream begins
            sampling = self._sampling_from_raw(req, kobold=False)
            spec = self._request_grammar(req)
            if spec is not None:
                sampling[GRAMMAR_KEY] = dict(spec, think=False)      # held from the first generated token
            if stop is not None:
                sampling["stop"] = stop
            sampling[BIAS_KEY] = checked_bias(req, svc.engine)
            stream = bool(req.get("stream", True))
            self._open_live("strm-" + uuid.uuid4().hex[:24], req)
            self._take_turn(stream, prompt="")
            svc.load()
            cancel = self._client_cancel()

            def check_override(merged):
                # an input line passes its fields straight to the engine, also ones outside the request's own subset
                if merged.get("samplers_order") is None and merged.get("sampler_order") is not None:
                    merged = {**merged, "samplers_order": merged["sampler_order"]}
                try:
                    self._check_raw_sampling(merged)
                except (ValueError, OverflowError) as exc:
                    field = str(exc).partition(":")[0]
                    where = f"sampling.{field}" if field.isidentifier() and field in merged else "sampling"
                    raise ValueError(f"{where}: invalid or disabled sampler in input chunk") from None

            inp = BodyInputStream(lambda line: next(_chunks_of((line,))))
            try:
                self._start_body_feed(inp, (line for line in lines if line and not line.isspace()))
                gen = svc.run_stream(inp, max_new, sampling, cancel, session=self._session_id(req),
                                     live=self.live, pin_session=self._pin_session(), check_override=check_override)
                if stream:
                    self._stream_session(gen, cancel)
                else:
                    self._json(200, self._session_answer(gen))
            finally:
                try:
                    self._stop_body_feed()
                finally:
                    inp.cancel()                              # discard and close the pending input spool

        def _stream_session(self, gen, cancel):
            """The session as SSE: {"chunk": i, "text": ...} per piece, {"chunk": i, "done": ...} at each chunk's
            end, {"done": ...} for the session, keep-alives while it waits. The first event is read before the
            headers go out, so what the session finds wrong with the request is still answered as the request's
            own error; once the headers have gone, do_POST's answers reach the client as error events."""
            it = iter(gen)
            try:
                first = next(it)
            except StopIteration:
                first = None                                  # run_stream always ends with its done: unreachable
            index = 0                                         # the chunk the pieces being written belong to
            try:
                for kind, x in (itertools.chain((first,), it) if first is not None else it):
                    if not self.sse_open:
                        self._sse()
                    if kind == "ping":
                        self.wfile.write(b": keep-alive\n\n")
                    elif kind == "piece":
                        self.wfile.write(b"data: " + json.dumps({"chunk": index, "text": x}).encode() + b"\n\n")
                    elif kind == "chunk":
                        i, done = x
                        self.wfile.write(b"data: " + json.dumps({"chunk": i, "done": done}).encode() + b"\n\n")
                        index = i + 1
                    elif kind == "done":
                        self.wfile.write(b"data: " + json.dumps({"done": x}).encode() + b"\n\ndata: [DONE]\n\n")
                    self.wfile.flush()
            except OSError:
                cancel.set()                                  # the client left mid-session: the engine hears STOP

        def _session_answer(self, gen):
            """The whole session as one JSON object ("stream": false): each chunk's text and done, the session's
            text, its totals."""
            chunks, parts, done = [], [], None
            for kind, x in gen:
                if kind == "piece":
                    parts.append(x)
                elif kind == "chunk":
                    i, d = x
                    chunks.append({"chunk": i, "text": "".join(parts), **{k: d[k] for k in
                                                              ("finish", "completion_tokens", "prompt_tokens",
                                                               "reused") if k in d}})
                    parts = []
                elif kind == "done":
                    done = x
            prompt = (done or {}).get("prompt_tokens", 0)
            total = (done or {}).get("completion_tokens", 0)
            return {"id": self.live.id, "object": "completion.session", "created": int(time.time()),
                    "model": svc.model, "text": "".join(c["text"] for c in chunks), "chunks": chunks,
                    "usage": {"prompt_tokens": prompt, "completion_tokens": total, "total_tokens": prompt + total}}

        def _kobold_generate(self, req):
            """KoboldCpp's POST /api/v1/generate (sync) and /api/extra/generate/stream (SSE): the horde worker's
            text API.  The prompt continues raw; the samplers are the horde set (rep_pen, top_a, tfs, typical,
            dynatemp, smoothing, xtc; mirostat is refused).  `stop_sequence` strings end the generation and are
            left out of the text, as koboldcpp's `trim_stop` (its default, true) has them; with `trim_stop`
            false the stop string that ended the generation is the text's end."""
            kobold_stream = self.path.split("?")[0].rstrip("/") == "/api/extra/generate/stream"
            prompt = req.get("prompt")
            if not isinstance(prompt, str):
                raise ValueError("prompt: a string")
            max_new = _checked_max_tokens(req, "max_length")
            sampling = self._sampling_from_raw(req, kobold=True)
            spec = self._request_grammar(req)
            if spec is not None:
                sampling[GRAMMAR_KEY] = dict(spec, think=False)      # held from the first generated token
            stop = req.get("stop_sequence")
            if stop is not None and (not isinstance(stop, list) or not all(isinstance(x, str) for x in stop)):
                raise ValueError("stop_sequence: a list of strings")
            if stop:
                sampling["stop"] = stop
                stop_strings(sampling)
            trim_stop = req.get("trim_stop")
            if trim_stop is not None and not isinstance(trim_stop, bool):
                raise ValueError("trim_stop: true or false")
            self._open_live("kcpp-" + uuid.uuid4().hex[:24], req)
            self._take_turn(kobold_stream, prompt=prompt)
            svc.load()
            ctx = svc.engine.max_context
            if ctx <= 0:
                ctx = getattr(svc.engine, "known_ctx", 0)
            unset = max_new <= 0
            if unset:
                max_new = max(0, ctx - CTX_SLACK) if ctx else 4096
            prompt_text = PromptText(svc.tok, prompt, (), clip=unset or svc.fit_max_tokens)
            prompt_text.max_new = max_new
            cancel = self._client_cancel()

            pieces = []

            def kept_stop(done):
                """The stop string the text keeps: koboldcpp leaves it in only with trim_stop false."""
                return (done.get("stop_sequence") or "") if trim_stop is False else ""

            def collect():
                text, done = [], None
                for kind, x in svc.run_raw(prompt_text, max_new, sampling, cancel,
                                                session=self._session_id(req), live=self.live,
                                                pin_session=self._pin_session()):
                    if kind == "piece":
                        text.append(x)
                    elif kind == "done":
                        done = x
                return "".join(text), done

            if not kobold_stream:
                text, done = collect()
                return self._json(200, {"results": [{"text": text + kept_stop(done)}]})
            raw_gen = svc.run_raw(prompt_text, max_new, sampling, cancel, session=self._session_id(req), live=self.live,
                                  pin_session=self._pin_session())
            stream_gen = primed(raw_gen, prompt_text)
            try:
                self._sse()
                for kind, x in stream_gen:
                    if kind == "piece":
                        pieces.append(x)
                        self.wfile.write(b"data: " + json.dumps({"token": x}).encode() + b"\n\n")
                    elif kind == "ping":
                        self.wfile.write(b": keep-alive\n\n")
                    elif kind == "done":
                        text = "".join(pieces) + kept_stop(x)
                        self.wfile.write(b"data: " + json.dumps({"text": text, "events": None,
                                                                 "finish_reason": x["finish"]}).encode() + b"\n\n")
                    self.wfile.flush()
            except (ClientGone, OSError):
                cancel.set()
            finally:
                try:
                    stream_gen.close()
                finally:
                    raw_gen.close()

    return Handler


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind a port that is already serving, and requests then land on
    # either one (a forgotten second start).  Without it the second start fails loudly instead.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 256      # socketserver's backlog of 5 resets some clients of a burst of simultaneous connections

    svc: Service | None = None          # set on the main listener: closing it ends the sampler serve() started
    router: Router | None = None

    def server_close(self):
        super().server_close()
        if self.router is not None and not isinstance(self.router.shared, Service):
            self.router.stop_telemetry()
        engine_port = getattr(self.svc, "engine_httpd", None)
        if engine_port is not None:
            engine_port.shutdown()
            engine_port.server_close()
        stop = getattr(getattr(self.svc, "telemetry", None), "stop", None)
        if stop is not None:
            stop()
        explorer = getattr(self.svc, "_vram_explorer", None)
        if explorer is not None:
            explorer.close()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):   # a hang-up needs no stack trace
            super().handle_error(request, client_address)


def listen_socket(fd: int) -> socket.socket:
    """The listening TCP socket already open on descriptor `fd` (--listen-fd), as systemd socket activation passes
    one. ValueError when the descriptor holds something else."""
    if fd < 0:
        raise ValueError(f"--listen-fd {fd}: not a socket")
    try:
        sock = socket.socket(fileno=fd)
    except OSError as e:
        raise ValueError(f"--listen-fd {fd}: not a socket ({e.strerror or e})") from None
    why = ""
    try:
        listening = (sock.family in (socket.AF_INET, socket.AF_INET6) and sock.type == socket.SOCK_STREAM
                     and sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
    except OSError as e:                # a state that can't be read is refused, never assumed
        listening, why = False, f" ({e.strerror or e})"
    if not listening:
        sock.detach()
        raise ValueError(f"--listen-fd {fd}: not a listening TCP socket{why}")
    sock.set_inheritable(False)     # systemd passes it inheritable; no process the server starts may hold the API's socket
    return sock


def _listen(target, host: str, port: int, remote: bool = False, engine: bool = False, sock=None) -> ThreadingHTTPServer:
    if sock is None:
        httpd = Server((host, port), make_handler(target, remote, engine))
    else:                                               # --listen-fd: bound and listening already
        httpd = Server((host, port), make_handler(target, remote, engine), bind_and_activate=False)
        httpd.socket.close()
        httpd.socket, httpd.server_address = sock, sock.getsockname()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def serve(target, host="127.0.0.1", port=7232, sock=None) -> ThreadingHTTPServer:
    """Listen for one model (a Service) or for a router's models; TaDaMoo's own services start once a model is there.
    `sock` (--listen-fd): the API's listening socket in place of binding `host`:`port`."""
    router = as_router(target)
    httpd = _listen(router, host, port, sock=sock)
    httpd.svc = ServiceView(router)
    httpd.router = router
    if router.services:                                 # with models still to register, start_harness waits for them
        start_harness(httpd)
    return httpd


def start_harness(httpd) -> None:
    """The sampler, the engine port and TaDaMoo's services of a listening server whose model is registered."""
    router, svc = httpd.router, httpd.svc
    host = httpd.server_address[0]
    if isinstance(router.shared, Service):              # one model: its own sampler, as it always had
        router.shared.start_telemetry()
    else:
        router.start_telemetry()
    if getattr(svc, "engine_port", 0):
        try:
            svc.engine_httpd = _listen(router, host, svc.engine_port, engine=True)
            print(f"[server] engine port: http://{host}:{svc.engine_port}/v1 (the loaded model alone)", file=sys.stderr, flush=True)
        except OSError as e:
            print(f"[server] warning: engine port {svc.engine_port} not opened: {e} (--engine-port)", file=sys.stderr, flush=True)
            svc.engine_port = 0
    global _PLAN_HOST
    _PLAN_HOST = httpd                                          # the planner starts conversations of the agent through this server's handler
    threading.Thread(target=_start_planner, args=(svc, httpd.server_address[1]), daemon=True, name="planner-start").start()
    threading.Thread(target=_start_routines, daemon=True, name="routines-start").start()
    threading.Thread(target=netwatch_api.start_if_enabled, daemon=True, name="netwatch-start").start()
    threading.Thread(target=_start_telegram, args=(httpd,), daemon=True, name="telegram-start").start()
    threading.Thread(target=_resume_a2a, args=(httpd,), daemon=True, name="a2a-resume").start()
    threading.Thread(target=rea_api.start_if_enabled, args=(lambda: _CAPS.rescan() if _CAPS is not None else None,), daemon=True, name="rea-start").start()
    threading.Thread(target=canary_api.reattach, daemon=True, name="canary-reattach").start()
    if getattr(svc, "keys", None) is None:
        svc.keys = ApiKeys(userdata.path("api-keys.json"), key_dir=userdata.path("vault"))
    if getattr(svc, "remote", None) is None:
        svc.remote = RemoteAccess(userdata.path("remote.json"), httpd.server_address[1], lambda ip, p: _listen(router, ip, p, remote=True))
        threading.Thread(target=svc.remote.apply, daemon=True, name="remote-listener").start()      # asking Tailscale for its address can take a moment
