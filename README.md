# FRIDAY — Assistente Pessoal Multimodal de IA

Assistente pessoal desktop em Python (PyQt6 + Gemini Live API) com escuta passiva contínua ativada por voz (`"Friday"`), visão multimonitor de alta nitidez, controle de cursor DPI-aware com agente visual autônomo, telemetria completa do PC, avatar Pokémon interativo andando/voando pelas telas e integração nativa ao ecossistema Google.

## Principais Recursos

- **Escuta Passiva Contínua + Ativação por `"Friday"`**
  - Mantém o microfone aberto ouvindo, entendendo e memorizando informações importantes silenciosamente (`save_memory` + histórico SQLite), **sem interromper conversas com outras pessoas**.
  - Ativa a conversa imediata ao ouvir **`"Friday"`** (mantendo o diálogo contínuo sem precisar repetir o nome) e retorna à escuta silenciosa ao agradecer (`"obrigado"`, `"valeu"`) ou comandar descanso (`"pode descansar"`, `"tchau"`).
- **Avatar Pokémon na Área de Trabalho (56 Pokémon · 560 Sprites)**
  - Baseado nos sprites de [`Ez-quasedev/pokepet`](https://github.com/Ez-quasedev/pokepet) (5 estilos oficiais + Shiny + evoluções).
  - Balão de fala em tempo real sincronizado com as respostas da FRIDAY, aura de voz roxa (`#8a2be2`), passeio livre por todas as telas, **voo 2D com animação de voo** para Pokémon voadores/flutuantes (Charizard, Rayquaza, Lugia, Dragonite, Gyarados, Gengar, Mew, Mewtwo, Gardevoir etc.) e modo **Voo Livre** para qualquer Pokémon.
  - **Sempre sobreposto a qualquer programa, exceto o Microsoft Teams** (controle nativo de Z-order Win32).
- **Visão Multimonitor & Contexto Real do Desktop**
  - Captura individual em alta nitidez (`1440px` LANCZOS + `media_resolution: high`) de todas as telas conectadas, acompanhada da posição do cursor, janela em foco e lista de janelas abertas por monitor.
- **Controle de Cursor de Alta Precisão & Agente Visual Autônomo**
  - Motor Win32 DPI-aware para múltiplos monitores (incluindo coordenadas negativas), digitação Unicode/pt-BR, localizador híbrido (**Windows UI Automation + Gemini Vision Grounding 0–1000 por monitor**) e agente autônomo multi-etapas (`autonomous_task`) em ciclo **Observar → Raciocinar → Agir → Verificar**.
- **Telemetria & Inteligência Local do PC (`pc_intelligence`)**
  - 10 domínios em tempo real: CPU, RAM, GPU (carga, temperatura e VRAM), processos mais pesados, discos e arquivos recentes, rede/velocidade/portas TCP, hardware/COM/Bluetooth/impressoras, janelas abertas, área de transferência, Event Viewer do Windows, apps de inicialização e ambiente Dev/IoT.
- **Integração Nativa ao Ecossistema Google**
  - Plugins prontos para **Gmail**, **Google Calendar & Meet**, **Google Drive**, **Google Docs / Sheets / Slides**, **Google Tasks & Contacts**, **YouTube** e **Google Home / Chromecast** com autenticação OAuth 2.0 unificada (`Conectar-Google-FRIDAY.cmd`).
- **Biometria Neural de Voz (Voice Lock)** e extensibilidade por `actions/` e `plugins/`.

## Instalação e Execução (Windows)

```powershell
# 1. Crie e ative o ambiente virtual (Python 3.11+)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instale as dependências
pip install -r requirements.txt

# 3. Configure suas chaves (copie o exemplo e insira sua Gemini API Key)
copy configpi_keys.json.example configpi_keys.json

# 4. Inicie a FRIDAY
.\Iniciar-FRIDAY.cmd
```

### Conectar ao Ecossistema Google (Opcional)
1. Coloque seu arquivo OAuth Desktop (`google_credentials.json`) em `config/integrations/google_credentials.json`.
2. Execute `Conectar-Google-FRIDAY.cmd` (ou peça por voz *"Friday, conecte minha conta Google"*).

## Privacidade & Segurança
Nenhum arquivo de credencial, chave de API, banco de memória pessoal ou perfil biométrico é versionado neste repositório (todos protegidos via `.gitignore`).
