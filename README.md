# FRIDAY — Assistente Pessoal Multimodal de IA

Assistente pessoal desktop em Python (PyQt6 + Gemini Live API) com **áudio full-duplex paralelo** (escuta e fala simultâneas com interrupção instantânea por voz), escuta passiva contínua ativada por `"Friday"`, visão multimonitor de alta nitidez, controle de cursor DPI-aware com agente visual autônomo, telemetria local completa do PC, avatar Pokémon interativo andando/voando pelas telas e integração nativa ao ecossistema Google.

## Principais Recursos

- **Captação de Áudio Aprimorada & Full-Duplex Paralelo (Barge-In por Voz)**
  - DSP em tempo real (`core/audio_dsp.py`): filtro passa-alta de 2ª ordem em 85 Hz, expansor suave de ruído ambiente, AGC guiado por SNR e limitador suave (`tanh`), com blocos de `32 ms`.
  - Escuta e fala em paralelo com cancelamento de eco espectral (`core/echo.py`), pre-roll de `480 ms` e corte de áudio em `< 50 ms` ao interromper falando *"Para"*, *"Pode parar"*, *"Chega"* ou já dando um novo comando.
- **Escuta Passiva Contínua + Ativação por `"Friday"`**
  - Ouve, entende e salva informações relevantes silenciosamente sem interromper conversas com terceiros; entra em conversa ativa ao ouvir **`"Friday"`** e volta à escuta silenciosa ao agradecer (`"obrigado"`, `"valeu"`) ou comandar descanso (`"pode descansar"`, `"tchau"`).
- **Avatar Pokémon na Área de Trabalho (56 Pokémon · 560 Sprites)**
  - Sprites de [`Ez-quasedev/pokepet`](https://github.com/Ez-quasedev/pokepet) (5 estilos + Shiny + evoluções), balão de fala em tempo real, passeio livre por todas as telas, **voo 2D com animação de voo** para Pokémon voadores/flutuantes e modo **Voo Livre** para qualquer espécie.
  - Sempre sobreposto a qualquer programa, **exceto Microsoft Teams** (Z-order Win32 nativo).
- **Visão Multimonitor, Controle de Cursor DPI-Aware & Agente Autônomo**
  - Captura individual em alta nitidez (`1440px` LANCZOS) de todos os monitores + contexto de janelas/cursor, localizador híbrido (**Windows UI Automation + Gemini Vision Grounding 0–1000**) e agente autônomo multi-etapas (`autonomous_task`).
- **Telemetria Local do PC (`pc_intelligence`)**
  - 10 domínios: CPU, RAM, GPU (carga, temperatura e VRAM), processos mais pesados, armazenamento/arquivos recentes, rede/portas TCP, hardware/COM/Bluetooth/impressoras, janelas abertas, área de transferência, Event Viewer, inicialização e ambiente Dev/IoT.
- **Integração Nativa ao Ecossistema Google**
  - Gmail, Calendar & Meet, Drive, Docs/Sheets/Slides, Tasks & Contacts, YouTube e Google Home (`Conectar-Google-FRIDAY.cmd`).

## Execução Rápida (Windows — `.venv` já incluso!)

Este repositório já inclui o ambiente virtual `.venv` portátil (sem caches nem caminhos pessoais) pronto para rodar com Python 3.11:

```powershell
# 1. Configure suas chaves (copie o exemplo e insira sua Gemini API Key)
copy configpi_keys.json.example configpi_keys.json

# 2. Inicie a FRIDAY diretamente usando o .venv incluso
.\Iniciar-FRIDAY.cmd
```

*(Caso prefira recriar o ambiente do zero em outro Python/SO, use `pip install -r requirements-frozen.txt`.)*
