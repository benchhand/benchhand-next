---
title: Showcases
description: Designs made with benchhand, shown from their records, and how to send in your own.
sidebar:
  order: 1
---

A showcase shows a real design that went through the benchhand flow: what it is, the stages it passed and the decisions made at each, with the renders, drawings and findings from its record.
Read one to see what a design record holds before you start your own.

## The showcases

| Showcase | What it shows | Status |
|---|---|---|
| [A cable-harness anchor for a telescope mount](/showcases/gem-harness-anchor/) | A 3D-printed breakaway cable holder, from the first question to a provisional DETAIL gate. It has the concept variants, the drawings and a motion study, and an honest list of what the project found. | Live |
| The V6 engine | A V6 engine designed with benchhand as a second worked example. It will walk the eleven steps from the project-start questions to a release attempt that stays blocked, with a screenshot of each step and the prompts used. | Planned, once the later stages of the flow are built. |
| A lamp arm | A lamp arm as a smaller worked example next to the bracket tutorial. | Planned |

## Submit a showcase

You can send in your own design. A showcase works for any design that went through benchhand, whether it finished or stopped part way. A project that is honest about what it found helps the next reader more than a tidy one.

### What to include

- **A short description:** what the product is and who it is for, in plain words. Say how far the project got.
- **Screenshots or a GIF:** the concept variants, the layout, the parts, a motion study, and any analysis result you have. A GIF helps where motion shows a step better than a still.
- **The drawings:** previews as PNG or SVG, each linked to its PDF. Use the latest version of the design.
- **The flow stages used:** which stages the project went through, and one or two key decisions at each, with the reason.
- **What you learned:** what went well, what the tools got wrong, and what you would change.
- **A licence for the assets:** say which licence covers your images, drawings and text, and that you may publish them. The repository default is MPL-2.0.

Keep the set small. Aim for under 15 MB in total, and copy only the files the page shows. Don't add the whole design record, your work folders, or paths from your own machine.

### How to send it

Pick one:

- **Open an issue.** Open a new issue in the repository and choose the "Submit a showcase" form ([`showcase.yml`](repo:.github/ISSUE_TEMPLATE/showcase.yml)). It asks for the list above. A maintainer turns it into a page with you.
- **Open a pull request.** Add a page under `site/src/content/docs/showcases/`, and put its images and PDFs under `site/public/showcases/<slug>/`. Copy the layout of the [test project showcase](/showcases/gem-harness-anchor/). Add an entry for your asset folder to [`REUSE.toml`](repo:REUSE.toml) with your licence and name as the rights holder. [`CONTRIBUTING.md`](repo:CONTRIBUTING.md) covers the contributor license agreement, which CLA Assistant asks you to sign on your first pull request.

A maintainer reviews each showcase before it is published. We check that the assets are yours to publish, that the page doesn't claim more than the record shows, and that nothing private is in the files.
