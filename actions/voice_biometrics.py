"""
Voice Biometrics & Voice Lock action for ULTRON / FRIDAY (`actions/voice_biometrics.py`).

Allows the user to enter Voice Enrollment Mode, identify who is speaking, list
enrolled voiceprints, toggle Total Voice Lock, or remove a voice profile (behind
human HUD confirmation).
"""
from __future__ import annotations

from typing import Any

from core import confirm, outcome
from core.voice_id import get_voice_gate


def voice_biometrics(
    parameters: dict[str, Any],
    player: Any = None,
    speak: Any = None,
    session_memory: Any = None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    speaker_name = str(params.get("speaker_name") or "").strip()
    gate = get_voice_gate()

    if action in ("enroll", "open_panel"):
        if not speaker_name and action == "enroll":
            speaker_name = "Usuário"
        auto_start = bool(params.get("auto_start", action == "enroll"))
        if player and hasattr(player, "open_voice_biometrics"):
            player.open_voice_biometrics(
                prefill_name=speaker_name,
                auto_record=auto_start,
            )
        if auto_start:
            return outcome.done(
                "voice_biometrics_enroll",
                speaker=speaker_name,
                summary=(
                    f"Modo de cadastro biométrico de voz aberto no HUD para '{speaker_name}'. "
                    "Avise em uma frase curta que a gravação da amostra iniciará em instantes assim que você terminar de falar, "
                    "bastando ler a frase exibida na tela."
                ),
            )
        return outcome.done(
            "voice_biometrics_panel",
            summary="Painel visual de Biometria de Voz aberto no HUD.",
        )

    if action in ("status", "identify", "who_am_i"):
        st = gate.status_summary()
        active = st["active_speaker"] or "Nenhum locutor verificado neste turno"
        pct = st["active_similarity_pct"]
        lock_txt = "ATIVO (bloqueio total para desconhecidos)" if st["effective_lock_active"] else (
            "AGUARDANDO 1º CADASTRO" if st["voice_lock_enabled"] and st["profiles_count"] == 0 else "DESATIVADO"
        )
        names = ", ".join(f"{p['name']} ({p['samples_count']} amostras)" for p in st["profiles"]) or "nenhum"
        return outcome.done(
            "voice_biometrics_status",
            active_speaker=active,
            similarity_pct=pct,
            voice_lock=lock_txt,
            enrolled_profiles=names,
        )

    if action == "list":
        profs = gate.store.list_profiles()
        if not profs:
            return outcome.done(
                "voice_biometrics_list",
                count=0,
                profiles="Nenhuma voz cadastrada ainda.",
            )
        desc = "; ".join(
            f"{p['name']} [{p['role']}, {p['samples_count']} amostra(s)]" for p in profs
        )
        return outcome.done("voice_biometrics_list", count=len(profs), profiles=desc)

    if action == "set_lock":
        enabled = bool(params.get("enabled", True))
        gate.store.set_voice_lock(enabled)
        if not enabled:
            gate.reset_session()
        if player and hasattr(player, "refresh_voice_lock_badge"):
            player.refresh_voice_lock_badge()
        state_str = "ATIVADO (só responde a vozes cadastradas)" if enabled else "DESATIVADO (responde a qualquer voz)"
        return outcome.done("voice_biometrics_lock", voice_lock=state_str)

    if action == "delete":
        if not speaker_name:
            return outcome.failed("voice_biometrics_delete", "Informe o nome do perfil de voz a remover.")

        def _do_delete() -> str:
            removed = gate.store.delete_profile(speaker_name)
            gate.reset_session()
            if player and hasattr(player, "refresh_voice_lock_badge"):
                player.refresh_voice_lock_badge()
            return (
                f"Perfil biométrico '{speaker_name}' removido."
                if removed
                else f"Perfil '{speaker_name}' não encontrado."
            )

        return confirm.request(
            "voice_biometrics_delete",
            "Biometria de Voz: remover perfil",
            f"Confirma excluir permanentemente o perfil biométrico de voz de '{speaker_name}'?",
            _do_delete,
        )

    return outcome.failed("voice_biometrics", f"Ação desconhecida: {action}")


TOOL = {
    "name": "voice_biometrics",
    "description": (
        "Manages Speaker Recognition, Voice Enrollment Mode, and Total Voice Lock (biometria de voz). "
        "Call this tool WHENEVER the user asks to:\n"
        "- Register/enroll a voice or enter voice registration mode ('cadastrar minha voz', 'modo de cadastro de voz', 'cadastre a voz de Maria', 'gravar minha biometria de voz') -> action='enroll'\n"
        "- Open the voice biometrics panel ('abrir painel de biometria de voz') -> action='open_panel'\n"
        "- Ask who is speaking or check voice recognition status ('quem está falando?', 'reconhece minha voz?', 'status da biometria de voz') -> action='status'\n"
        "- List registered voices ('quais vozes estão cadastradas?', 'listar perfis de voz') -> action='list'\n"
        "- Enable or disable Voice Lock ('ativar bloqueio de voz', 'desativar bloqueio de voz', 'só responder à minha voz') -> action='set_lock'\n"
        "- Delete a registered voice profile ('remover voz de...', 'excluir perfil de voz') -> action='delete'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["enroll", "open_panel", "status", "list", "set_lock", "delete"],
                "description": "Biometric operation to perform.",
            },
            "speaker_name": {
                "type": "STRING",
                "description": "Person's name for 'enroll' (default 'Usuário' if user says 'minha voz') or 'delete'.",
            },
            "enabled": {
                "type": "BOOLEAN",
                "description": "True to enable Voice Lock, False to disable (used with action='set_lock').",
            },
            "auto_start": {
                "type": "BOOLEAN",
                "description": "If True (default for 'enroll'), automatically starts guided microphone recording on the HUD.",
            },
        },
        "required": ["action"],
    },
    "handler": voice_biometrics,
}
