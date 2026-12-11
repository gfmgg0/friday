"""
Voice & text control action for FRIDAY's Pokémon desktop companion (`pokemon_avatar`).
"""
from __future__ import annotations

from typing import Any
from core import outcome
from core.pokepet_avatar import BEHAVIOR_LABELS, SPECIES_CATALOG, STYLE_LABELS, find_species


def pokemon_avatar(
    parameters: dict[str, Any],
    player: Any = None,
    speak: Any = None,
    session_memory: Any = None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()

    if action == "list":
        names = ", ".join((f"{s.name} (voador)" if s.can_fly else s.name) for s in SPECIES_CATALOG)
        return outcome.done("pokemon_avatar", count=len(SPECIES_CATALOG), pokemon=names)

    if action in ("list_flyers", "flyers", "voadores"):
        flyers = ", ".join(s.name for s in SPECIES_CATALOG if s.can_fly)
        return outcome.done("pokemon_avatar", flyers=flyers)

    if player is None or not hasattr(player, "control_pokepet"):
        return outcome.failed("pokemon_avatar", "O avatar Pokémon requer a interface desktop da FRIDAY ativa.")

    # Validate Pokémon name/ID before dispatching to UI thread
    if action in ("change", "select", "set", "trocar"):
        target = params.get("pokemon") or params.get("name") or ""
        sp = find_species(target)
        if not sp:
            sample = ", ".join(s.name for s in SPECIES_CATALOG[:16])
            return outcome.failed(
                "pokemon_avatar",
                f"Pokémon '{target}' não encontrado no catálogo de 56 espécies (ex.: {sample}...).",
            )
        params = dict(params, action="change", pokemon=sp.id)
        res = player.control_pokepet(params)
        return outcome.done("pokemon_avatar", summary=res or f"Avatar alterado para {sp.name}.")

    if action == "style":
        raw = str(params.get("style") or "").strip().lower()
        alias_map = {
            "animado": "bw", "animated": "bw", "gif": "bw", "bw": "bw", "black": "bw", "white": "bw",
            "hgss": "hgss", "heartgold": "hgss", "soulsilver": "hgss", "pixel": "hgss",
            "gba": "gba", "firered": "gba", "leafgreen": "gba",
            "emerald": "emerald", "esmeralda": "emerald",
            "gbc": "gbc", "crystal": "gbc", "gameboy": "gbc", "retro": "gbc",
        }
        chosen = alias_map.get(raw, raw)
        if chosen not in STYLE_LABELS:
            return outcome.failed("pokemon_avatar", f"Estilo inválido '{raw}'. Use: bw, hgss, gba, emerald ou gbc.")
        params = dict(params, style=chosen)

    if action == "behavior":
        raw = str(params.get("behavior") or "").strip().lower()
        beh_map = {
            "all": "roam_all", "todas": "roam_all", "roam_all": "roam_all", "andar": "roam_all", "passear": "roam_all",
            "roam": "roam", "tela": "roam", "atual": "roam",
            "corner": "corner", "canto": "corner", "cantinho": "corner",
            "pinned": "pinned", "fixo": "pinned", "parar": "pinned", "parado": "pinned",
        }
        chosen = beh_map.get(raw, raw)
        if chosen not in BEHAVIOR_LABELS:
            return outcome.failed("pokemon_avatar", f"Modo inválido '{raw}'. Use: roam_all, roam, corner ou pinned.")
        params = dict(params, behavior=chosen)

    res = player.control_pokepet(params)
    return outcome.done("pokemon_avatar", summary=str(res or "Avatar Pokémon atualizado."))


TOOL = {
    "name": "pokemon_avatar",
    "description": (
        "Controls FRIDAY's live Pokémon desktop avatar (56 Pokémon from Ez-quasedev/pokepet roaming freely across all 3 screens, "
        "always on top of every program EXCEPT Microsoft Teams). "
        "14 natural flying/levitating Pokémon (Charizard, Dragonite, Lugia, Rayquaza, Gyarados, Dragonair, Gastly, Haunter, Gengar, Mew, Mewtwo, Gardevoir, Jigglypuff, Wigglytuff) "
        "soar freely across the entire 2D monitor area with wingbeat/levitation flying animation; ground Pokémon walk freely across screens and hop onto window bars, "
        "and can also fly with `fly` / `free_flight`. "
        "Use this whenever the user asks to change Pokémon, evolve, toggle shiny, fly/takeoff, land, toggle free flight, list flyers, change sprite style, resize, change walking mode, pet, special move, or show/hide."
    ),
    "brief": (
        "Controls FRIDAY's desktop Pokémon avatar: change Pokémon, fly/land, free_flight, evolve, shiny, style, size, walking mode, pet, special move, show/hide."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "status | list | list_flyers | change | evolve | fly | land | free_flight | shiny | style | behavior | scale | pet | special | show | hide",
            },
            "pokemon": {
                "type": "STRING",
                "description": "Pokémon name or Pokédex ID for 'change' or target Eeveelution for 'evolve' (e.g. 'Charizard', 'Rayquaza', 'Lugia', 'Gengar', 'Mew', 'Pikachu', 'Espeon').",
            },
            "enabled": {
                "type": "BOOLEAN",
                "description": "True/False for 'shiny' or 'free_flight'.",
            },
            "style": {
                "type": "STRING",
                "description": "Sprite style for 'style': bw (animated) | hgss | gba | emerald | gbc",
            },
            "behavior": {
                "type": "STRING",
                "description": "Movement mode for 'behavior': roam_all (all 3 screens) | roam (current screen) | corner | pinned",
            },
            "scale": {
                "type": "NUMBER",
                "description": "Sprite scale for 'scale' (1.5, 2.0, 2.5, 3.0).",
            },
        },
        "required": ["action"],
    },
    "handler": pokemon_avatar,
}
