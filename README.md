# TkStrike-ARM64

![Toolkit Preview](assets/images/preview.jpg)

Toolkit for running scoring software environments natively on Raspberry Pi 4 / 5 (Linux ARM64).

## Overview
This repository provides automated setup scripts and environment wrappers to configure a native 64-bit Linux runtime on Raspberry Pi OS (Debian Bookworm) for sports scoring systems using USB transceiver hardware.

## Disclaimer
This project does not distribute or redistribute proprietary binaries, application libraries, databases, or copyrighted assets. It uses a "Bring Your Own Binaries" (BYOB) model: users must supply their own legally acquired application directory.

## Requirements
- Raspberry Pi 4 (2 GB+ RAM) or Raspberry Pi 5
- Raspberry Pi OS 64-bit (Debian 12 Bookworm with Desktop)
- X11 display server (configured by the installer)

## Directory Structure
`	ext
TkStrike-ARM64/
├── app/                  <-- User-supplied licensed application folder
├── .gitignore
├── README.md
├── setup-pi.sh
└── run-tkstrike.sh
`

## Setup Instructions (English)
1. Clone this repository on the Raspberry Pi:
   `ash
   git clone https://github.com/Thorwald89/TkStrike-ARM64.git
   cd TkStrike-ARM64
   `
2. Copy your licensed application directory (pp/) into the repository folder.
3. Run the installer:
   `ash
   bash setup-pi.sh
   `
4. Reboot when prompted:
   `ash
   sudo reboot
   `
5. Launch the application:
   `ash
   ./run-tkstrike.sh
   `

---

## Istruzioni (Italiano)
1. Clona il repository sul Raspberry Pi:
   `ash
   git clone https://github.com/Thorwald89/TkStrike-ARM64.git
   cd TkStrike-ARM64
   `
2. Inserisci la tua cartella pp/ con regolare licenza d'uso.
3. Esegui l'installazione:
   `ash
   bash setup-pi.sh
   `
4. Riavvia il Raspberry Pi (sudo reboot).
5. Avvia il programma dal desktop o con ./run-tkstrike.sh.

