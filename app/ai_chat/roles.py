"""Visual separation for chat messages, including safe long-question previews."""
QUESTION_LINES = 12
QUESTION_CHARS = 1000


def question_preview(text: str) -> str | None:
    lines = text.splitlines()
    if len(lines) <= QUESTION_LINES and len(text) <= QUESTION_CHARS:
        return None
    excerpt = ' '.join(line.strip() for line in lines[:2]).strip()
    if not excerpt:
        return None
    return excerpt[:160].rstrip() + '…'


ROLE_CSS = """
    .ai-turn, .ai-chat-transcript { min-width: 0; }
    .ai-turn { row-gap: 1rem; }
    .ai-chat-transcript { row-gap: 1.8rem; }
    .ai-role-card { display: flex; flex-direction: column; gap: .65rem;
        min-width: 0; border: 1px solid; border-radius: .8rem; padding: .9rem 1rem; }
    .ai-role-question { align-self: flex-end; width: 76%; background: #edf5ff;
        color: #17334b; border-color: #a9c3db; }
    .ai-role-answer { align-self: flex-start; width: 94%; background: #fcfbf6;
        color: #242b24; border-color: #d7cfb8; border-inline-start: 4px solid #af8138; }
    .ai-role-head { gap: .55rem; width: 100%; min-width: 0; align-items: center; }
    .ai-role-badge { font-size: .82rem; font-weight: 700; line-height: 1.3;
        border-radius: .4rem; padding: .3rem .55rem; }
    .ai-role-question .ai-role-badge { background: #d2e5fa; color: #193854; }
    .ai-role-answer .ai-role-badge { background: #efe2c2; color: #4d3615; }
    .ai-role-model { font-size: .75rem; opacity: .82; overflow-wrap: anywhere; }
    .ai-role-text { white-space: pre-wrap; overflow-wrap: anywhere; width: 100%; }
    .ai-role-answer .ai-md-answer { min-width: 0; }
    .ai-role-fold { width: 100%; min-width: 0; }
    .ai-role-fold summary { cursor: pointer; padding: .45rem .6rem;
        border: 1px solid currentColor; border-radius: .4rem; font-size: .83rem; }
    .ai-role-fold[open] summary { margin-bottom: .6rem; }
    .body--dark .ai-role-question { background: #203441; color: #eff7fc; border-color: #486578; }
    .body--dark .ai-role-question .ai-role-badge { background: #375978; color: #e7f4ff; }
    .body--dark .ai-role-answer { background: #222820; color: #eef2e9;
        border-color: #4e5a4f; border-inline-start-color: #e4bd72; }
    .body--dark .ai-role-answer .ai-role-badge { background: #4c3d23; color: #ffe2a3; }
    @media (max-width: 650px) {
        .ai-role-question { width: 94%; }
        .ai-role-answer { width: 98%; }
        .ai-role-card { padding: .7rem; }
    }
"""
