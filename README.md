# Vektor

[Vektor dans mon homelab, sur mayoraz-net.ch](https://mayoraz-net.ch/homelab/)

![Release](https://img.shields.io/github/v/release/Tom1419-git/vektor)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama-FFFFFF?logo=ollama&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)

Assistant personnel auto-hébergé « Jarvis » : **canal Telegram en production**, canal
Alexa développé côté serveur mais pas encore activé sur l'appareil (voir
[DEPLOIEMENT-V1.md](DEPLOIEMENT-V1.md)), mémoire conversationnelle PostgreSQL, RAG sur
la documentation d'infrastructure et **outils live en lecture seule** (Proxmox, Docker,
services). Cerveau : **Qwen 2.5 14B** via Ollama, entièrement auto-hébergé.

## 🎯 Vektor en bref

Vektor est un assistant personnel auto-hébergé qui répond sur Telegram (le canal
vocal Alexa est construit mais pas encore opérationnel sur l'Echo). **Il est capable de** : fournir l'état réel d'une
infrastructure en moins d'une seconde (CPU, RAM, stockage, conteneurs, services,
torrents) sans jamais passer par le LLM pour les chiffres, répondre aux questions
générales avec un LLM local enrichi d'une documentation indexée (RAG) et de la
mémoire des conversations passées, et exécuter des actions d'administration selon
une **graduation de risque** (v1.7.0, étendue v1.8.0 avec les diagnostics) : les actions **réversibles ou
informationnelles** s'exécutent de façon autonome et immédiate (snapshot LXC
réversible purgé au bout de 7 jours, inventaire des snapshots, scan des mises à
jour Docker, fstrim) — tandis que les actions **critiques** (redémarrages,
rescans, application des mises à jour, pause des téléchargements) exigent toujours
une double confirmation explicite. **Il n'est pas capable de** : laisser le LLM
décider ou exécuter quoi que ce soit (les actions passent par un routeur
déterministe, jamais par l'inférence), faire une action hors de sa whitelist
fermée, écouter en continu hors Alexa, ni servir plusieurs
utilisateurs (whitelist stricte, mono-utilisateur). C'est un assistant fiable
et verrouillé, pas une IA omnipotente — un choix de sécurité assumé.

> 📖 **Détail complet des capacités, limitations et latences mesurées :
> [CAPACITES-V1.md](CAPACITES-V1.md)** — journal du déploiement problème par
> problème : [DEPLOIEMENT-V1.md](DEPLOIEMENT-V1.md)

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        TG["📱 Telegram"]
        AX["🔊 Alexa<br/>(non actif)"]
    end

    subgraph Serveur["🧠 Serveur Vektor (Docker)"]
        API["FastAPI<br/>/api/telegram · /api/alexa"]
        ORCH["Orchestrateur<br/>LangChain"]
        LLM["LLM<br/>Ollama"]
        RAG["RAG<br/>knowledge/ + pgvector"]
        TOOLS["Outils lecture seule<br/>API Proxmox · SSH forcé"]
    end

    subgraph Homelab["🏠 Homelab"]
        PVE["Proxmox VE\nCTs · Docker · stockage"]
    end

    subgraph Memo["💾 Mémoire"]
        PG[("PostgreSQL<br/>historique + contexte")]
    end

    TG -->|webhook| API
    AX -->|POST signé Amazon| API
    API --> ORCH
    ORCH --> RAG
    ORCH --> LLM
    ORCH --> TOOLS
    TOOLS -->|API 8006 + SSH forcé| PVE
    ORCH <--> PG
```

## Capacités V1

### Deux chemins de réponse : live ou LLM

| Type de question | Chemin | Latence mesurée |
|---|---|---|
| Donnée infra chiffrée ("état des CTs", "stockage libre", "quel/combien/montre…") | routeur → API Proxmox / SSH lecture seule, **sans LLM** | **< 1 s** |
| Question générale courte | Ollama Qwen 2.5 14B | 7 – 15 s |
| Question complexe / réponse longue | Ollama Qwen 2.5 14B | 15 – 60 s |

Les données live ne sont **jamais** déformées par le modèle : elles sont
renvoyées telles quelles. Le modèle reste chargé en RAM 2 h (`keep_alive`)
pour éviter le démarrage à froid.

### Ce qu'il sait faire

- **Infrastructure en temps réel** : CPU/RAM/swap/uptime du nœud Proxmox, liste
  des CTs (état, RAM, uptime), stockages (alerte au-delà de 90 %), inventaire
  Docker de tous les conteneurs, statut HTTP des services (Jellyfin, Sonarr,
  Radarr, Prowlarr, qBittorrent, Garmin Map)
- **Vie quotidienne** : questions générales en français, mémoire de conversation
  persistante (PostgreSQL), `/forget` pour tout effacer
- **Commandes Telegram** : `/status` (rapport infra complet, sans LLM),
  `/model` (fiche technique réelle : modèle, matériel, latence moyenne),
  `/seeds` (top torrents en seed + espace staging récupérable), `/ops`
  (exploitation : version déployée, conteneur, supervision), `/forget`,
  `/start`, `/help` + chat libre
- **Supervision élargie (lecture seule)** : rapports backups (vzdump Proxmox),
  DNS (sonde multi-résolveurs UDP/DoH) et monitoring (Healthchecks.io),
  disponibles en endpoints API et pour le LLM via le tool-calling
- **Actions d'écriture à double confirmation** (proposition → `OUI` explicite,
  TTL 2 min) : redémarrage Jellyfin, redémarrage d'un LXC,
  redémarrage d'un conteneur Docker, rescan de bibliothèque Sonarr/Radarr,
  pause/reprise globale qBittorrent

### Ce qu'il ne peut pas faire (choix de conception)

- Pas d'agent autonome : le LLM ne choisit ni n'exécute d'outils, le routage
  vers les données live est déterministe (mots-clés), pas une décision du modèle
- Whitelist d'actions fermée : "éteins le serveur" ou toute action hors liste
  est refusée — voulu
- Pas de voix opérationnelle : le canal Alexa (skill + serveur) est développé et
  validé dans le simulateur Amazon, mais l'Echo physique ne déclenche pas encore la
  skill — Telegram reste le seul canal réellement utilisé
- Français uniquement, mono-utilisateur assumé
- Modèle 14B quantifié : raisonnement limité sur les sujets complexes, faits
  récents susceptibles d'hallucination

## Déploiement

1. Copier `.env.example` vers `.env` (variables documentées dans le fichier).
2. Générer un mot de passe PostgreSQL et un token API aléatoire.
3. Renseigner `POSTGRES_PASSWORD`, `VEKTOR_API_TOKEN`, le modèle Ollama et la
   whitelist Telegram (user-ids autorisés, séparés par des virgules).
4. Lancer la stack :

```bash
docker compose up -d --build
```

5. Vérifier la santé :

```bash
curl http://127.0.0.1:8092/health
```

6. Activer le profil Telegram après création d'un bot dédié (BotFather) :

```bash
docker compose --profile telegram up -d telegram
```

Le code du canal Alexa est inclus (endpoint `https://<domaine>/api/alexa`, vérification
cryptographique Amazon complète : signature, horizon temporel, skill ID) et a été validé
dans le simulateur Amazon ; l'intégration sur appareil physique reste à finaliser —
interaction model, démarche et blocage rencontré détaillés dans
[DEPLOIEMENT-V1.md](DEPLOIEMENT-V1.md).

## Sécurité

- Telegram : **whitelist stricte par user-id** — personne d'autre ne peut parler au bot
- Alexa : vérification complète des requêtes Amazon, endpoint derrière HTTPS
- API interne : authentification par token (`X-Vektor-Token`), non exposée publiquement
- SSH vers l'hyperviseur : **forced command** — la clé n'exécute qu'un script
  fermé (`vektor-status` en lecture, `vektor-actions` en écriture), aucune
  commande libre possible ; les 7 actions de la whitelist sont les seules
  exécutables, les services critiques (DNS, auth) sont blacklistés
- Secrets hors Git (`secrets/` monté en lecture seule), prompt système
  interdisant la révélation de secrets au LLM
- Canaux Proxmox : API en lecture seule (token dédié, rôle PVEAuditor)

## Règles

- `.env` ne doit jamais être commité.
- Le token du bot ne doit pas être réutilisé depuis un bot d'administration existant.
- Le RAG fournit un contexte documentaire ; les états sont vérifiés en direct.
- Les secrets et clés privées sont exclus de `knowledge/`.

## Roadmap V2

La V1 est volontairement conservatrice (routage par mots-clés, mono-canal actif).
La V2 ouvre le projet vers un vrai assistant, sans changer l'architecture.

| # | Chantier | Objectif | Statut |
|---|---|---|---|
| 1 | **Activation du canal Alexa** | Débloquer la skill sur l'Echo physique (resynchro compte, marketplace FR) : le serveur et la vérification Amazon sont déjà prêts et validés dans le simulateur | 🚧 bloqué côté appareil — détail dans [DEPLOIEMENT-V1.md](DEPLOIEMENT-V1.md) |
| 2 | **Tool-calling natif** | Passer au tool-calling LangChain (`bind_tools`) : le LLM choisit lui-même quand interroger l'infra, au lieu du routeur par mots-clés — avec garde-fous : whitelist inchangée, double confirmation conservée | ✅ livré |
| 3 | **Assistant vocal local (wake-word RPi)** | openWakeWord + Whisper (STT) + Piper (TTS) sur Raspberry Pi : un canal vocal indépendant d'Amazon, branché sur la même API | 📋 planifié |
| 4 | **RAG enrichi** | Plusieurs sources de documentation, re-ranking des extraits, détection « la doc ne répond pas » pour limiter l'hallucination | ✅ livré (sections titre+corps, re-ranking IDF, détection hors sujet) |
| 5 | **Périmètre outils élargi** | Backups, DNS et monitoring en lecture seule via API avec credentials dédiées aux permissions minimales — jamais d'outil shell générique | ✅ livré (`/api/backups`, `/api/dns`, `/api/monitoring`) |
| 6 | **Canal web** | Mini client de chat servi par l'API (`/web`), token en sessionStorage, même agent que Telegram | ✅ livré (v1.5.0) |
| 7 | **Auto-supervision & multi-endpoint LLM** | Heartbeat Healthchecks du bot (down = bot mort), auto-test horaire des commandes avec alerte, réindexation auto de la doc, endpoint LLM de secours (machine locale via VPN, détecté au vol) | ✅ livré (v1.5.0) |
| 8 | **Exploitation & déploiement continu** | Commande `/ops` (version déployée, conteneur, supervision — lecture seule, sans LLM) + watcher de déploiement pull-based sur le VPS : tire les tags CI-verte depuis GitHub en HTTPS sortant, zéro secret chez GitHub, rollback auto si health check KO | ✅ livré (v1.5.3) |

La règle transversale reste la même pour toute la V2 : le LLM peut demander,
jamais exécuter seul — toute action d'écriture passe toujours par la whitelist
et la double confirmation.
