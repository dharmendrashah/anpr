---
register: product
---

# Product

## What it is

The ANPR Hub: a tool for watching the gate devices at the weighbridges, checking what they read, and
turning corrections into better models. Gate devices find the front of a vehicle, find its plate,
read it, and report. People here confirm or fix each report. Fixed reports become training data.

## Users

- **Support executive.** Sits at a desk in the weighbridge office, in daylight, on a large monitor.
  Works through a queue of captures. Needs to see what a gate saw, spot what is wrong, fix the plate
  number, and move on. Success is a clear queue and fewer wrong reads each week.
- **Ground team.** Stands at a gate with a phone. Opens one capture to check what happened to one
  truck. Needs it to work on a small screen.
- **Model owner.** Releases new model versions and wants proof they are better on real traffic.

## Principles

1. **Tables before cards.** Rows compare, cards decorate. Use a table for any list of more than a few
   things. An image appears as a small thumbnail column, and large only where a person must read the
   plate.
2. **Triage first.** The first thing on screen is what needs a person. Confidence is not that signal
   (a rear of a truck was read at 99%); a held read, a missing plate, a backend that finds no vehicle,
   a small vehicle and frames that disagree are.
3. **The URL is the state.** Every screen has a path, and every filter, sort, page and selected item
   is in the query string. A pasted link opens the same view. Every new page gets this by default.
4. **Fix and move on.** Saving a correction goes straight to the next capture. Keyboard first.
5. **The backend is a hint.** It validates a read; it never labels one. Plate text always comes from
   a person.

## Tone

Plain and short, like a colleague at the next desk. "Needs a look", "Not the front of a vehicle",
"Type what the plate says". No celebration banners, no em dashes, no marketing words.

## Anti-references

Dashboards of identical metric cards. Decorative gradients and glass. Confidence percentages used as
proof. Modals for work that deserves a page.

## Design direction

Restrained colour: tinted neutrals, one accent for the primary action and current selection. Green and
red mean state only (found, wrong). One sans family (Geist, already installed). Light theme: a desk
in daylight. Built with shadcn components and Tailwind, with the existing sidebar.
