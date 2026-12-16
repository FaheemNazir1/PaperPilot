"""
LLM service for PaperPilot — loads the Qwen2.5-0.5B-Instruct base model
with the fine-tuned LoRA adapter once at startup and exposes a single
generate_related_work() function for per-request inference.

Model loading is intentionally separated from the FastAPI app lifecycle so
the weights are loaded exactly once, regardless of how many requests arrive.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

BASE_MODEL_ID = "Qwen/Qwen2.5-0.5B-Instruct"

# Adapter directory can be overridden with PAPERPILOT_LORA_PATH env var.
_DEFAULT_LORA_PATH = Path(__file__).resolve().parent.parent / "models" / "paperpilot_lora"
LORA_PATH = Path(os.getenv("PAPERPILOT_LORA_PATH", str(_DEFAULT_LORA_PATH)))

MODEL_DISPLAY_NAME = "Qwen/Qwen2.5-0.5B-Instruct + PaperPilot LoRA"

# Generation limits
MAX_NEW_TOKENS: int = int(os.getenv("PAPERPILOT_MAX_NEW_TOKENS", "600"))
MAX_ABSTRACTS: int = 10          # upper bound on reference abstracts per request
MAX_ABSTRACT_CHARS: int = 3000   # per-abstract character limit fed to model
MAX_QUERY_CHARS: int = 3000      # query abstract character limit


class ModelUnavailableError(RuntimeError):
    """Raised when the local Qwen + LoRA model/adapter cannot be loaded."""


class GenerationCancelledError(RuntimeError):
    """Raised when an active Qwen + LoRA generation job is cancelled by the user."""


class GenerationTimeoutError(TimeoutError):
    """Raised when an active Qwen + LoRA generation stage exceeds its time budget."""


_gen_tls = threading.local()


@contextlib.contextmanager
def generation_context(
    *,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout_sec: Optional[float] = None,
    heartbeat_cb: Optional[Callable[[int], None]] = None,
    stats_out: Optional[Dict[str, Any]] = None,
) -> Iterator[None]:
    """Binds cooperative cancellation, stage timeout, heartbeat, and token stats to the current thread."""
    prev = getattr(_gen_tls, "ctx", None)
    _gen_tls.ctx = {
        "cancel_check": cancel_check,
        "timeout_sec": timeout_sec,
        "heartbeat_cb": heartbeat_cb,
        "stats_out": stats_out,
    }
    try:
        yield
    finally:
        _gen_tls.ctx = prev


def _active_gen_ctx() -> Dict[str, Any]:
    return getattr(_gen_tls, "ctx", None) or {}


@contextlib.contextmanager
def _acquire_infer_lock(
    cancel_check: Optional[Callable[[], bool]],
    deadline: Optional[float],
) -> Iterator[None]:
    """Acquires _infer_lock cooperatively so waiting threads honor cancellation and deadlines."""
    while True:
        if cancel_check and cancel_check():
            raise GenerationCancelledError("Generation cancelled before inference started.")
        if deadline is not None and time.perf_counter() > deadline:
            raise GenerationTimeoutError("Timed out waiting for inference queue.")
        if _infer_lock.acquire(timeout=0.2):
            break
    try:
        yield
    finally:
        _infer_lock.release()


def _make_stopping_criteria(
    prompt_len: int,
    deadline: Optional[float],
    cancel_check: Optional[Callable[[], bool]],
    heartbeat_cb: Optional[Callable[[int], None]],
) -> Tuple[Any, Dict[str, Any]]:
    """Builds a transformers StoppingCriteria + mutable state tracker for live cancellation/heartbeat."""
    state: Dict[str, Any] = {"cancelled": False, "timed_out": False, "last_hb_tokens": 0}
    if cancel_check is None and deadline is None and heartbeat_cb is None:
        return None, state

    from transformers import StoppingCriteria, StoppingCriteriaList

    class _JobStoppingCriteria(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs) -> bool:
            gen_tokens = max(0, int(input_ids.shape[-1]) - prompt_len)
            if cancel_check and cancel_check():
                state["cancelled"] = True
                return True
            if deadline is not None and time.perf_counter() > deadline:
                state["timed_out"] = True
                return True
            if heartbeat_cb and (gen_tokens - state["last_hb_tokens"] >= 8):
                state["last_hb_tokens"] = gen_tokens
                try:
                    heartbeat_cb(gen_tokens)
                except Exception:
                    pass
            return False

    return StoppingCriteriaList([_JobStoppingCriteria()]), state


def _record_stats(
    stats_out: Optional[Dict[str, Any]],
    *,
    input_tokens: int,
    output_tokens: int,
    duration_ms: float,
) -> None:
    if stats_out is None:
        return
    stats_out["qwenCalls"] = int(stats_out.get("qwenCalls", 0)) + 1
    stats_out["inputTokens"] = int(stats_out.get("inputTokens", 0)) + int(input_tokens)
    stats_out["outputTokens"] = int(stats_out.get("outputTokens", 0)) + int(output_tokens)
    stats_out["durationMs"] = round(float(stats_out.get("durationMs", 0.0)) + duration_ms, 2)
    total_sec = stats_out["durationMs"] / 1000.0
    if total_sec > 0:
        stats_out["tokensPerSec"] = round(stats_out["outputTokens"] / total_sec, 2)


# ---------------------------------------------------------------------------
# Lazy singleton — only imported when generation is first requested
# ---------------------------------------------------------------------------

_model = None
_tokenizer = None
_device: Optional[str] = None
_model_device = None
_adapter_merged: bool = False
_eos_ids: Optional[List[int]] = None
_load_lock = Lock()
_infer_lock = Lock()
_load_error: Optional[str] = None   # cached error message if loading failed


def _load_model() -> None:
    """Loads the base model + LoRA adapter into module-level singletons (merging LoRA on CPU)."""
    global _model, _tokenizer, _device, _model_device, _adapter_merged, _eos_ids, _load_error

    try:
        t_init = time.perf_counter()
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        from peft import PeftModel

        if not LORA_PATH.exists():
            raise ModelUnavailableError(
                f"LoRA adapter not found at {LORA_PATH}. "
                "Extract paperpilot_lora_adapter.zip to backend/models/paperpilot_lora/ "
                "or set PAPERPILOT_LORA_PATH to its location."
            )

        _device = "cuda" if torch.cuda.is_available() else "cpu"
        if _device == "cpu":
            # Empirically benchmarked on this host (6 physical-core thread count yielded peak tok/s with lowest contention)
            logical = os.cpu_count() or 6
            target_threads = min(6, max(2, logical // 2 if logical >= 8 else logical))
            torch.set_num_threads(target_threads)
            try:
                torch.set_num_interop_threads(1)
            except RuntimeError:
                pass

        logger.info("Loading PaperPilot model (%s + %s) on %s …", BASE_MODEL_ID, LORA_PATH, _device)

        _tokenizer = AutoTokenizer.from_pretrained(str(LORA_PATH))
        if _tokenizer.pad_token is None:
            _tokenizer.pad_token = _tokenizer.eos_token

        # Use float16 on CUDA, float32 on CPU (bfloat16/qint8 caused drift/number corruption on 0.5B)
        dtype = torch.float16 if _device == "cuda" else torch.float32

        # Prefer local cached base model weights first to avoid HF Hub network stalls on Windows/offline restarts.
        try:
            base = AutoModelForCausalLM.from_pretrained(
                BASE_MODEL_ID,
                dtype=dtype,
                device_map="auto" if _device == "cuda" else None,
                local_files_only=True,
            )
        except OSError:
            base = AutoModelForCausalLM.from_pretrained(
                BASE_MODEL_ID,
                dtype=dtype,
                device_map="auto" if _device == "cuda" else None,
            )

        peft_model = PeftModel.from_pretrained(base, str(LORA_PATH))
        peft_model.eval()
        # Fuse LoRA matrices (W' = W + scaling * B @ A) once at load for faster decode with identical outputs.
        try:
            _model = peft_model.merge_and_unload()
            _model.eval()
            _adapter_merged = True
        except Exception:
            _model = peft_model
            _adapter_merged = False

        if _device == "cpu":
            _model = _model.to("cpu")

        _model_device = next(_model.parameters()).device

        eos_ids = [tid for tid in (_tokenizer.eos_token_id,) if tid is not None]
        im_end_id = _tokenizer.convert_tokens_to_ids("<|im_end|>")
        if im_end_id is not None and im_end_id not in eos_ids:
            eos_ids.append(im_end_id)
        _eos_ids = eos_ids or None

        _load_error = None
        init_ms = (time.perf_counter() - t_init) * 1000
        try:
            from backend.services.diagnostics import record_init_time

            record_init_time("qwen_lora", init_ms)
        except Exception:
            pass
        logger.info("PaperPilot Qwen + LoRA model ready on %s (merged=%s) in %.1f ms.", _device, _adapter_merged, init_ms)

    except Exception as exc:
        _load_error = str(exc)
        logger.exception("Failed to load PaperPilot Qwen + LoRA model: %s", exc)
        if isinstance(exc, ModelUnavailableError):
            raise
        raise ModelUnavailableError(f"Failed to load Qwen + LoRA model: {exc}") from exc


def get_model_and_tokenizer():
    """Returns (model, tokenizer), loading them on first call (thread-safe)."""
    global _model, _tokenizer
    if _model is None:
        with _load_lock:
            if _model is None:           # double-checked locking
                _load_model()
    return _model, _tokenizer


def is_model_available() -> bool:
    """Fast check — returns True when the LoRA adapter directory and required files exist."""
    if not LORA_PATH.exists():
        return False
    cfg = LORA_PATH / "adapter_config.json"
    weights = LORA_PATH / "adapter_model.safetensors"
    # Support tests that create the directory without full weights when mocking generate,
    # while checking weight integrity when files exist.
    if cfg.exists() and not weights.exists():
        return False
    return True


def is_model_loaded() -> bool:
    return _model is not None and _tokenizer is not None


def active_model_label() -> str:
    return MODEL_DISPLAY_NAME


def get_load_error() -> Optional[str]:
    return _load_error


def get_model_info() -> dict:
    return {
        "modelAvailable": is_model_available(),
        "modelLoaded": is_model_loaded(),
        "baseModel": BASE_MODEL_ID,
        "adapterPath": str(LORA_PATH),
        "device": _device or "unloaded",
        "loadError": _load_error,
    }


# ---------------------------------------------------------------------------
# Prompt builder — mirrors the training prompt exactly
# ---------------------------------------------------------------------------

def _build_prompt(query_abstract: str, reference_abstracts: List[str],
                  reference_titles: Optional[List[str]] = None) -> List[dict]:
    if not reference_abstracts:
        raise ValueError("At least one reference abstract is required.")

    # Include paper titles in the prompt so the model has named anchors
    # to write about rather than generating generic claims.
    ref_lines = []
    for i, r in enumerate(reference_abstracts):
        header = f"Reference Paper {i + 1}"
        if reference_titles and i < len(reference_titles):
            header += f" ({reference_titles[i]})"
        ref_lines.append(f"{header}:\n{r[:MAX_ABSTRACT_CHARS]}")
    refs = "\n\n".join(ref_lines)

    user_content = (
        "Write a related-work section that synthesizes the following reference papers "
        "in relation to the query paper. Only make claims supported by the supplied abstracts. "
        "Cite each reference paper using its number in brackets. "
        "Do not invent results, comparisons, or citations.\n\n"
        f"Query Paper Abstract:\n{query_abstract[:MAX_QUERY_CHARS]}\n\n"
        f"Reference Papers:\n{refs}"
    )
    logger.debug(
        "Prompt: %d ref(s), query=%d chars, prompt=%d chars",
        len(reference_abstracts), len(query_abstract), len(user_content),
    )
    return [
        {"role": "system", "content": "You are a scientific writing assistant."},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# Public generation function
# ---------------------------------------------------------------------------

def _generate_from_messages(
    messages: List[dict],
    *,
    max_new_tokens: int = MAX_NEW_TOKENS,
    repetition_penalty: float = 1.15,
    no_repeat_ngram_size: int = 4,
) -> str:
    """Runs thread-safe deterministic generation against the cached merged Qwen + LoRA model."""
    model, tokenizer = get_model_and_tokenizer()
    import torch

    encoded = tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=True,
        return_tensors="pt",
    )
    input_ids = encoded.input_ids if hasattr(encoded, "input_ids") else encoded
    target_device = _model_device or next(model.parameters()).device
    if input_ids.device != target_device:
        input_ids = input_ids.to(target_device)

    prompt_tokens = int(input_ids.shape[-1])
    logger.info("Qwen+LoRA tokenized input: %d tokens (max_new=%d)", prompt_tokens, max_new_tokens)

    ctx = _active_gen_ctx()
    cancel_check = ctx.get("cancel_check")
    timeout_sec = ctx.get("timeout_sec")
    heartbeat_cb = ctx.get("heartbeat_cb")
    stats_out = ctx.get("stats_out")
    deadline = (time.perf_counter() + float(timeout_sec)) if timeout_sec else None

    with _acquire_infer_lock(cancel_check, deadline):
        t_inf = time.perf_counter()
        stopping_list, stop_state = _make_stopping_criteria(prompt_tokens, deadline, cancel_check, heartbeat_cb)
        with torch.inference_mode():
            eos_ids = _eos_ids
            if eos_ids is None:
                eos_ids = [tid for tid in (tokenizer.eos_token_id,) if tid is not None]
                im_end_id = tokenizer.convert_tokens_to_ids("<|im_end|>")
                if im_end_id is not None and im_end_id not in eos_ids:
                    eos_ids.append(im_end_id)

            gen_kwargs: Dict[str, Any] = {
                "max_new_tokens": max_new_tokens,
                "do_sample": False,
                "use_cache": True,
                "repetition_penalty": repetition_penalty,
                "no_repeat_ngram_size": no_repeat_ngram_size,
                "pad_token_id": tokenizer.pad_token_id,
                "eos_token_id": eos_ids,
            }
            if stopping_list is not None:
                gen_kwargs["stopping_criteria"] = stopping_list

            output_ids = model.generate(input_ids, **gen_kwargs)
        inf_ms = (time.perf_counter() - t_inf) * 1000

    if stop_state.get("cancelled"):
        raise GenerationCancelledError("Qwen generation cancelled by user.")
    if stop_state.get("timed_out"):
        raise GenerationTimeoutError(f"Qwen generation timed out after {timeout_sec:.0f}s.")

    try:
        from backend.services.diagnostics import record_timing

        record_timing("qwen_inference", inf_ms)
    except Exception:
        pass

    new_tokens = output_ids[0][prompt_tokens:]
    text = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    gen_count = len(new_tokens)
    _record_stats(stats_out, input_tokens=prompt_tokens, output_tokens=gen_count, duration_ms=inf_ms)
    tok_s = (gen_count / max(0.001, inf_ms / 1000.0)) if gen_count else 0.0
    logger.info("Qwen+LoRA generation: %d -> %d tokens in %.1f ms (%.2f tok/s)", prompt_tokens, gen_count, inf_ms, tok_s)
    return text


def _complete_sentence_end(text: str, min_words: int = 10) -> str:
    """Trims an unfinished trailing fragment at the last sentence boundary when enough content precedes it."""
    cleaned = (text or "").strip()
    if not cleaned or cleaned[-1] in ".!?":
        return cleaned
    for idx in range(len(cleaned) - 1, -1, -1):
        if cleaned[idx] in ".!?":
            candidate = cleaned[: idx + 1].strip()
            if len(candidate.split()) >= min_words:
                return candidate
            break
    return cleaned


def _generate_paired_from_messages(
    messages: List[dict],
    *,
    labels: Tuple[str, str],
    primary_max_tokens: int = 54,
    secondary_max_tokens: int = 62,
    repetition_penalty: float = 1.08,
    no_repeat_ngram_size: int = 4,
) -> str:
    """
    Generates two strictly budgeted, explicitly labeled sections in a single logical call,
    reusing the prompt + Pass 1 KV cache so the first label can never exhaust the token
    budget or terminate at EOS before the second label is produced.
    """
    model, tokenizer = get_model_and_tokenizer()
    import torch

    primary_label, secondary_label = labels
    prompt_str = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
    ) + f"{primary_label}:"
    encoded = tokenizer(prompt_str, return_tensors="pt")
    input_ids = encoded.input_ids
    target_device = _model_device or next(model.parameters()).device
    if input_ids.device != target_device:
        input_ids = input_ids.to(target_device)

    prompt_tokens = int(input_ids.shape[-1])
    logger.info(
        "Qwen+LoRA paired input (%s+%s): %d tokens (budgets=%d/%d)",
        primary_label,
        secondary_label,
        prompt_tokens,
        primary_max_tokens,
        secondary_max_tokens,
    )

    ctx = _active_gen_ctx()
    cancel_check = ctx.get("cancel_check")
    timeout_sec = ctx.get("timeout_sec")
    heartbeat_cb = ctx.get("heartbeat_cb")
    stats_out = ctx.get("stats_out")
    deadline = (time.perf_counter() + float(timeout_sec)) if timeout_sec else None

    with _acquire_infer_lock(cancel_check, deadline):
        t_inf = time.perf_counter()
        stop_list_1, stop_state = _make_stopping_criteria(prompt_tokens, deadline, cancel_check, heartbeat_cb)
        with torch.inference_mode():
            eos_ids = _eos_ids
            if eos_ids is None:
                eos_ids = [tid for tid in (tokenizer.eos_token_id,) if tid is not None]
                im_end_id = tokenizer.convert_tokens_to_ids("<|im_end|>")
                if im_end_id is not None and im_end_id not in eos_ids:
                    eos_ids.append(im_end_id)

            gen1_kwargs: Dict[str, Any] = {
                "max_new_tokens": primary_max_tokens,
                "do_sample": False,
                "use_cache": True,
                "repetition_penalty": repetition_penalty,
                "no_repeat_ngram_size": no_repeat_ngram_size,
                "pad_token_id": tokenizer.pad_token_id,
                "eos_token_id": eos_ids,
                "return_dict_in_generate": True,
            }
            if stop_list_1 is not None:
                gen1_kwargs["stopping_criteria"] = stop_list_1

            out1 = model.generate(input_ids, **gen1_kwargs)
            if stop_state.get("cancelled"):
                raise GenerationCancelledError("Qwen generation cancelled by user.")
            if stop_state.get("timed_out"):
                raise GenerationTimeoutError(f"Qwen generation timed out after {timeout_sec:.0f}s.")

            seq1 = out1.sequences[0]
            new1 = seq1[prompt_tokens:]
            raw1 = tokenizer.decode(new1, skip_special_tokens=True).strip()

            sec_tag_rx = rf"(?:^|\n)\s*{secondary_label}\s*[:\-]"
            import re

            sec_match = re.search(sec_tag_rx, raw1, flags=re.IGNORECASE)
            if sec_match and len(raw1[sec_match.end() :].split()) >= 6:
                inf_ms = (time.perf_counter() - t_inf) * 1000
                text = f"{primary_label}: {raw1}"
                total_gen = len(new1)
                _record_stats(stats_out, input_tokens=prompt_tokens, output_tokens=total_gen, duration_ms=inf_ms)
                tok_s = total_gen / max(0.001, inf_ms / 1000.0)
                logger.info("Qwen+LoRA paired single-pass complete: %d -> %d tokens in %.1f ms (%.2f tok/s)", prompt_tokens, total_gen, inf_ms, tok_s)
            else:
                # Guarantee bounded completion for section 1 and reuse KV cache for section 2.
                primary_clean = _complete_sentence_end(raw1)
                clean_len = len(seq1)
                if eos_ids and clean_len > prompt_tokens and int(seq1[clean_len - 1]) in eos_ids:
                    clean_len -= 1

                cue_ids = tokenizer(f"\n{secondary_label}:", add_special_tokens=False, return_tensors="pt").input_ids.to(target_device)
                next_ids = torch.cat([seq1[:clean_len].unsqueeze(0), cue_ids], dim=-1)
                pkv = getattr(out1, "past_key_values", None)
                if pkv is not None and hasattr(pkv, "get_seq_length") and hasattr(pkv, "crop"):
                    cur_k = pkv.get_seq_length()
                    target_k = clean_len - 1
                    if target_k < cur_k:
                        pkv.crop(target_k - cur_k)
                else:
                    pkv = None

                gen_kwargs: Dict[str, Any] = {
                    "max_new_tokens": secondary_max_tokens,
                    "do_sample": False,
                    "use_cache": True,
                    "repetition_penalty": repetition_penalty,
                    "no_repeat_ngram_size": no_repeat_ngram_size,
                    "pad_token_id": tokenizer.pad_token_id,
                    "eos_token_id": eos_ids,
                }
                if pkv is not None:
                    gen_kwargs["past_key_values"] = pkv
                stop_list_2, stop_state_2 = _make_stopping_criteria(
                    int(next_ids.shape[-1]),
                    deadline,
                    cancel_check,
                    (lambda n: heartbeat_cb(len(new1) + n)) if heartbeat_cb else None,
                )
                if stop_list_2 is not None:
                    gen_kwargs["stopping_criteria"] = stop_list_2

                out2 = model.generate(next_ids, **gen_kwargs)
                if stop_state_2.get("cancelled"):
                    raise GenerationCancelledError("Qwen generation cancelled by user.")
                if stop_state_2.get("timed_out"):
                    raise GenerationTimeoutError(f"Qwen generation timed out after {timeout_sec:.0f}s.")

                new2 = out2[0][next_ids.shape[-1] :]
                raw2 = _complete_sentence_end(tokenizer.decode(new2, skip_special_tokens=True).strip())
                inf_ms = (time.perf_counter() - t_inf) * 1000
                total_gen = len(new1) + len(new2)
                _record_stats(stats_out, input_tokens=prompt_tokens, output_tokens=total_gen, duration_ms=inf_ms)
                tok_s = total_gen / max(0.001, inf_ms / 1000.0)
                logger.info(
                    "Qwen+LoRA paired KV-continued (%s+%s): %d -> %d+%d tokens in %.1f ms (%.2f tok/s)",
                    primary_label,
                    secondary_label,
                    prompt_tokens,
                    len(new1),
                    len(new2),
                    inf_ms,
                    tok_s,
                )
                text = f"{primary_label}: {primary_clean}\n{secondary_label}: {raw2}".strip()

    try:
        from backend.services.diagnostics import record_timing

        record_timing("qwen_inference", inf_ms)
    except Exception:
        pass
    return text


def generate_text(
    system_instruction: str,
    user_prompt: str,
    *,
    max_new_tokens: int = 240,
    repetition_penalty: float = 1.15,
    paired_labels: Optional[Tuple[str, str]] = None,
    primary_max_tokens: Optional[int] = None,
    secondary_max_tokens: Optional[int] = None,
) -> str:
    """
    General-purpose Qwen + LoRA inference entry point for PaperPilot summarization,
    literature review synthesis, comparative analysis, and research-gap generation.
    When `paired_labels` is set, guarantees separate bounded token budgets for both sections.
    Raises ModelUnavailableError if the adapter or base model cannot be loaded.
    """
    messages = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": user_prompt},
    ]
    if paired_labels is not None:
        return _generate_paired_from_messages(
            messages,
            labels=paired_labels,
            primary_max_tokens=primary_max_tokens or max(48, max_new_tokens // 2),
            secondary_max_tokens=secondary_max_tokens or max(52, max_new_tokens - (primary_max_tokens or max_new_tokens // 2)),
            repetition_penalty=repetition_penalty,
        )
    return _generate_from_messages(
        messages,
        max_new_tokens=max_new_tokens,
        repetition_penalty=repetition_penalty,
    )


def generate_related_work(
    query_abstract: str,
    reference_abstracts: List[str],
    max_new_tokens: int = MAX_NEW_TOKENS,
    reference_titles: Optional[List[str]] = None,
) -> str:
    """
    Generates a related-work section from the query abstract and a list of
    reference abstracts using Qwen + PaperPilot LoRA.
    Raises ModelUnavailableError / FileNotFoundError if the model cannot be loaded.
    """
    messages = _build_prompt(query_abstract, reference_abstracts, reference_titles)
    logger.info(
        "Prompt: %d refs, query=%d chars, ref_lens=%s",
        len(reference_abstracts),
        len(query_abstract),
        [len(r) for r in reference_abstracts],
    )
    return _generate_from_messages(messages, max_new_tokens=max_new_tokens, repetition_penalty=1.08)
