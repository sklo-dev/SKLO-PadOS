![SKLO | Pad OS — home and work within reach](docs/assets/pados-banner.svg)

<div align="center">

[Українська](README.md) · **English**

[Purpose](#purpose) · [Interface](#interface) · [Platform](#platform) · [Development status](#development-status)

</div>

# SKLO Pad OS

**Home and work within reach.**

A personal home tablet based on Linux: a clear overview of the home, projects and useful tools in one touch interface.

> **Early development · Private repository.** The product name is provisional. This repository's initial design and interface reference do not constitute a published OS implementation or an installable image. The mockups are not screenshots of a working shell.

## Purpose

SKLO Pad OS is an independent product in the SKLO family, designed for a personal Xiaomi Mi Pad 2. Its purpose is a convenient home workspace, not a general-purpose distribution for arbitrary devices.

| Area | Intended experience |
|---|---|
| Home screen | Clock, weather, calendar, home and project status widgets. |
| Smart Home and Bashta | Clear status, notifications and access to the relevant systems. |
| Work tools | Access to Claude, Codex, the TrueNAS web interface and AnyDesk. |
| Navigation | A favourites Dock, separate app launcher and consistent status bar. |

These are intended capabilities, not a list of implemented or tested features.

## Interface

The repository banner shows the two agreed core screens plus a separate terminal window to underline that this is a real Linux tablet for work, not only a launcher surface.

![Concept 4: home screen and app launcher](docs/assets/concept-04.svg)

*Concept 4, 1 December 2026. All displayed values and statuses are illustrative.*

**Information first.** A widget-based home screen, with apps accessible from the Dock or app launcher. Bashta is one of several independent projects, not the centre of the OS.

**Calm design.** A dark graphite and teal palette, prominent clock, readable cards and restrained accents. No duplicated hardware navigation.

**Lightweight by design.** Device limitations take priority over complex effects. Heavy web interfaces are opened one at a time.

[Design reference (Ukrainian)](docs/design/README.md) · [Original HTML prototype](docs/design/concept-04.html) (open locally in a browser)

## Platform

| Parameter | Current scope |
|---|---|
| Device | Xiaomi Mi Pad 2 |
| Architecture | Intel x86 |
| RAM | 2 GB |
| Network | Wi-Fi, home environment |
| Foundation | Debian / Linux — current development direction |
| Other devices | Outside current scope |

Boot, drivers, touch, audio, Wi-Fi, power and suspend must be verified individually on the target device.

## The SKLO family

[Bashta](https://github.com/sklo-dev/SKLO-Bashta) · [Smart Home](https://github.com/sklo-dev/SKLO-Smart_Home) · [SKLO Media](https://github.com/sklo-dev/SKLO-Media) · [Dorfell](https://github.com/sklo-dev/Dorfell) · [Pakunok](https://github.com/sklo-dev/Pakunok)

A common brand and design language do not mean shared code or merged products. Pad OS displays available information and provides access to the corresponding tools. Home network and device changes belong to their respective systems and require the owner's approval.

## Development status

Local technical experiments on boot and system components are in progress. Concept 4 is the current visual reference. No stable release, installable image or supported feature list has been announced.

**Privacy and safety.** The tablet is intended for home use, without external access to its services. Administrator passwords are not stored on the tablet; secrets and private data do not belong in this repository. System installation, flashing, partitioning and erasure require separate authorisation, a backup and a recovery path.

**Licence:** not yet selected for this repository. Existing licences of Debian, Linux and other third-party components remain applicable. A private repository does not authorise publication of code or images.
