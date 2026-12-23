"""Agentic AI workflow built with LangGraph, conversational memory, and Google Gemini."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, StateGraph

from src.config import (
    CHAT_HISTORY_MAX_MESSAGES,
    DEFAULT_RETRIEVAL_K,
    GEMINI_CHAT_MODEL,
    classify_api_error,
    require_google_api_key,
)
from src.rag import extract_citations, get_kb_stats, retrieve_documents

_ERROR_MODES = {"Error", "Configuration Required"}

_FOLLOWUP_PATTERN = re.compile(
    r"\b(it|its|that|those|this|these|they|them|their|above|previous|earlier|same|"
    r"more|else|also|further|again|another|summarize|elaborate|clarify|continue|expand)\b",
    re.IGNORECASE,
)


class AgentState(TypedDict, total=False):
    query: str
    standalone_query: str
    needs_rag: bool
    context: List[str]
    sources: List[Dict[str, Any]]
    citations: List[Dict[str, Any]]
    retrieval_error: Optional[str]
    chat_history: List[Dict[str, str]]
    answer: str


def _extract_text(content: Any) -> str:
    """Normalize LangChain message content (string or list of blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
    return str(content)


def normalize_chat_history(
    chat_history: Optional[List[Dict[str, Any]]],
    max_messages: int = CHAT_HISTORY_MAX_MESSAGES,
) -> List[Dict[str, str]]:
    """Filter error turns, validate roles, and trim history to a clean window."""
    if not chat_history:
        return []

    cleaned: List[Dict[str, str]] = []
    for turn in chat_history:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role", "")).strip().lower()
        mode = str(turn.get("mode", "")).strip()
        content = str(turn.get("content", "")).strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if role == "assistant" and mode in _ERROR_MODES:
            continue
        cleaned.append({"role": role, "content": content})

    window = cleaned[-max_messages:]
    while window and window[0]["role"] == "assistant":
        window.pop(0)
    return window


def _format_history_snippet(chat_history: List[Dict[str, str]], max_turns: int = 4) -> str:
    """Render recent turns concisely for routing and query rewriting."""
    recent = chat_history[-max_turns:]
    if not recent:
        return ""
    lines = []
    for turn in recent:
        prefix = "User" if turn["role"] == "user" else "Assistant"
        snippet = turn["content"].replace("\n", " ").strip()
        if len(snippet) > 240:
            snippet = snippet[:240] + "..."
        lines.append(f"{prefix}: {snippet}")
    return "\n".join(lines)


def _needs_query_rewrite(query: str, chat_history: List[Dict[str, str]]) -> bool:
    """Return True when a query likely depends on prior conversation context."""
    if not chat_history:
        return False
    words = query.split()
    if len(words) <= 5:
        return True
    return bool(_FOLLOWUP_PATTERN.search(query))


def rewrite_query_for_retrieval(
    query: str,
    chat_history: List[Dict[str, str]],
) -> str:
    """Rewrite a follow-up question into a standalone search query for ChromaDB."""
    if not _needs_query_rewrite(query, chat_history):
        return query

    history_text = _format_history_snippet(chat_history, max_turns=6)
    prompt = (
        "Rewrite the user's latest question into a concise, self-contained search query "
        "for vector database retrieval using the conversation history only to resolve "
        "references (like 'it', 'that', 'the second step'). "
        "Do NOT answer the question. Return ONLY the rewritten query text.\n\n"
        f"Conversation:\n{history_text}\n\n"
        f"Latest Question: {query}"
    )
    try:
        llm = get_llm()
        response = llm.invoke([HumanMessage(content=prompt)])
        rewritten = _extract_text(response.content).strip().strip('"').strip("'")
        if rewritten and len(rewritten) <= 400:
            return rewritten
    except Exception:
        # Keep original query if rewriting fails; retrieval will report any real DB/API error.
        pass
    return query


def get_llm() -> ChatGoogleGenerativeAI:
    """Lazily instantiate the Gemini chat model so imports never fail without a key."""
    api_key = require_google_api_key()
    return ChatGoogleGenerativeAI(
        model=GEMINI_CHAT_MODEL,
        google_api_key=api_key,
    )


def router_node(state: AgentState) -> Dict[str, Any]:
    """Decide whether the query should use RAG or direct LLM knowledge."""
    stats = get_kb_stats()
    if not stats["indexed"]:
        # No documents indexed yet — skip unnecessary retrieval and router call.
        return {"needs_rag": False}

    llm = get_llm()
    doc_list = ", ".join(stats["pdf_files"][:10]) or "uploaded PDFs"
    history = normalize_chat_history(state.get("chat_history"))
    history_snippet = _format_history_snippet(history, max_turns=4)
    history_block = (
        f"\nRecent Conversation:\n{history_snippet}\n"
        if history_snippet
        else ""
    )

    prompt = (
        "You are a routing agent for DevMind AI.\n"
        f"Available indexed documents: {doc_list}.\n"
        "Decide if the user's latest query may benefit from searching these uploaded documents (RAG) "
        "or can be answered purely with general software engineering/AI knowledge (DIRECT).\n"
        "If the latest query is a follow-up to a document-related conversation, choose RAG.\n"
        "Reply ONLY with 'RAG' or 'DIRECT'.\n"
        f"{history_block}\n"
        f"Latest Query: {state['query']}"
    )
    response = llm.invoke([HumanMessage(content=prompt)])
    decision = _extract_text(response.content).upper()
    return {"needs_rag": "RAG" in decision}


def retrieve_node(state: AgentState) -> Dict[str, Any]:
    """Contextualize follow-ups and fetch top matching chunks from ChromaDB."""
    history = normalize_chat_history(state.get("chat_history"))
    search_query = rewrite_query_for_retrieval(state["query"], history)

    try:
        sources = retrieve_documents(
            search_query,
            k=DEFAULT_RETRIEVAL_K,
            raise_on_error=True,
        )
        retrieval_error = None
    except FileNotFoundError as exc:
        sources = []
        retrieval_error = str(exc)
    except Exception as exc:
        sources = []
        retrieval_error = classify_api_error(exc)["message"]

    citations = extract_citations(sources)
    context = [
        f"[Source: {item['source']}, Page {item['page']}]\n{item['content']}"
        for item in sources
    ]
    return {
        "standalone_query": search_query,
        "context": context,
        "sources": sources,
        "citations": citations,
        "retrieval_error": retrieval_error,
    }


def generate_node(state: AgentState) -> Dict[str, Any]:
    """Generate the final response using optional RAG context and conversation memory."""
    llm = get_llm()
    context_text = "\n\n---\n\n".join(state.get("context", []))
    retrieval_error = state.get("retrieval_error")

    system_prompt = (
        "You are DevMind AI, a sharp software engineering and AI assistant.\n"
        "Follow these grounding rules strictly:\n"
        "1. When document context is provided, ground your answer in it and cite sources inline "
        "using exact filename and page number in brackets, e.g., [guide.pdf, p.2].\n"
        "2. Do not invent document citations or page numbers that are not in the retrieved context.\n"
        "3. Use the conversation history to answer follow-up questions coherently.\n"
        "4. If the retrieved context is empty or insufficient, clearly state that the uploaded "
        "documents did not contain the answer before providing general expertise."
    )

    messages: List[BaseMessage] = [SystemMessage(content=system_prompt)]

    for turn in normalize_chat_history(state.get("chat_history")):
        if turn["role"] == "user":
            messages.append(HumanMessage(content=turn["content"]))
        else:
            messages.append(AIMessage(content=turn["content"]))

    if context_text:
        user_content = (
            f"Retrieved Context:\n{context_text}\n\n"
            f"User Question: {state['query']}"
        )
    elif retrieval_error:
        user_content = (
            "Note: Document retrieval failed due to an error, so no document excerpts were retrieved. "
            "Briefly acknowledge that document search was unavailable, then answer from general knowledge "
            "without inventing any document citations.\n\n"
            f"User Question: {state['query']}"
        )
    else:
        user_content = state["query"]

    messages.append(HumanMessage(content=user_content))

    response = llm.invoke(messages)
    return {"answer": _extract_text(response.content)}


def route_decision(state: AgentState) -> str:
    return "retrieve" if state.get("needs_rag") else "generate"


def _build_workflow():
    workflow = StateGraph(AgentState)
    workflow.add_node("router", router_node)
    workflow.add_node("retrieve", retrieve_node)
    workflow.add_node("generate", generate_node)

    workflow.set_entry_point("router")
    workflow.add_conditional_edges(
        "router",
        route_decision,
        {
            "retrieve": "retrieve",
            "generate": "generate",
        },
    )
    workflow.add_edge("retrieve", "generate")
    workflow.add_edge("generate", END)
    return workflow.compile()


devmind_agent = _build_workflow()


def ask_devmind(
    query: str,
    chat_history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Run the DevMind AI LangGraph workflow and return a structured result."""
    clean_query = (query or "").strip()
    if not clean_query:
        return {
            "query": "",
            "standalone_query": "",
            "needs_rag": False,
            "mode": "Error",
            "context": [],
            "sources": [],
            "citations": [],
            "retrieval_error": None,
            "answer": "Please enter a non-empty question.",
            "error": "Empty query",
        }

    normalized_history = normalize_chat_history(chat_history)

    try:
        result = devmind_agent.invoke(
            {
                "query": clean_query,
                "standalone_query": clean_query,
                "needs_rag": False,
                "context": [],
                "sources": [],
                "citations": [],
                "retrieval_error": None,
                "chat_history": normalized_history,
                "answer": "",
            }
        )
        needs_rag = bool(result.get("needs_rag"))
        sources = result.get("sources", []) or []
        citations = result.get("citations") or extract_citations(sources)
        retrieval_error = result.get("retrieval_error")

        if needs_rag and sources:
            mode = "RAG + Agent"
        elif needs_rag and retrieval_error:
            mode = "RAG Error (Fallback)"
        elif needs_rag:
            mode = "RAG Fallback (No Docs Matched)"
        else:
            mode = "Direct GenAI"

        return {
            "query": clean_query,
            "standalone_query": result.get("standalone_query", clean_query),
            "needs_rag": needs_rag,
            "mode": mode,
            "context": result.get("context", []),
            "sources": sources,
            "citations": citations,
            "retrieval_error": retrieval_error,
            "answer": result.get("answer", ""),
            "error": None,
        }
    except ValueError as exc:
        return {
            "query": clean_query,
            "standalone_query": clean_query,
            "needs_rag": False,
            "mode": "Configuration Required",
            "context": [],
            "sources": [],
            "citations": [],
            "retrieval_error": None,
            "answer": str(exc),
            "error": str(exc),
        }
    except Exception as exc:
        classified = classify_api_error(exc)
        mode = "Configuration Required" if classified["kind"] in {"invalid_key", "permission_denied"} else "Error"
        return {
            "query": clean_query,
            "standalone_query": clean_query,
            "needs_rag": False,
            "mode": mode,
            "context": [],
            "sources": [],
            "citations": [],
            "retrieval_error": None,
            "answer": classified["message"],
            "error": classified["message"],
        }
