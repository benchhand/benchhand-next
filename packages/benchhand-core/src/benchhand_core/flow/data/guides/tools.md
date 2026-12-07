<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Tool notes

Each heading below is a tool name, and the text under it says when to use that tool. A tool's descriptor says what the tool does and what it needs first. A guide that lists a tool shows its note here.

## flow.guide

Call it before you start work, when you join a project, and after every gate or stage change. It names the stage, the open gates and the next action. Call it again when you are unsure what comes next.

## flow.transition

Use it to move the project to the next stage, or to pass a gate. For a gate that asks the user, pass the user's approval: the channel, who approved and their words. The tool records the gate decision itself, so do not write that decision first with `record.write_decision`. Read the gate with `flow.gate_packet` first.

## flow.gate_packet

Use it before you ask the user to pass a gate, or before you pass one yourself. It shows what the gate needs and what is still missing.

## project.open

Call it first in a session that has no project. With no arguments it reports the project the session is bound to. To bind the session, pass the absolute path of a folder that holds a project record. If it refuses because the folder holds no project, follow the create action when the response offers one. When it offers none, tell the user that creating a project is not available yet.

## project.questions

Use it at the specify stage to get the project-start questions with their defaults, so that you ask the user each one.

## project.record_profile

Use it after the user has answered the project-start questions, to record the answers in the project's profile. Never fill in an answer for the user.

## project.check_profile

Use it to check that the profile is settled before a build, and when validation reports a missing or unapproved profile.

## record.read

Use it to read the record: the requirements, the parts, the interfaces, the evidence and the decisions. Read before you write, so that you add to what is there and don't repeat it.

## record.validate

Use it after you change the record, and before you ask for a gate, to find every error and fix it.

## record.add_requirement

Use it to record one requirement, with its criteria, its source and its verification method. Record a requirement only from what the user or a source states.

## record.add_part

Use it to record a part with its function, its material or an unknown, its service scope and its route.

## record.add_interface

Use it to record an interface between two parts, with its fit, its datums, its dimension states and how it is verified.

## record.add_evidence

Use it to record evidence bound to a requirement, a subject and a condition. Record only what a check or test showed. An unknown stays unknown.

## record.write_decision

Use it for a design decision, such as the route or the variant you select at a gate that does not ask. Record it with your reason, or with the user's words when the user chose. Do not use it to record a gate approval: `flow.transition` takes the approval and records the gate decision itself.

## env.doctor

Use it before the first build, and when a tool fails for a reason that looks like the environment. It reports what is missing.

## selection.assess

Use it at the intent stage on the recorded alternatives, before you recommend a route. It only reports. Run it again when its inputs change.

## concept.add_variant

Use it to add a variant to the concept scene. Keep at most four live.

## concept.set_primitive

Use it to add or change the primitive shapes of a variant. Keep node ids stable across variants.

## concept.check

Use it after every edit of the scene, and fix every error before you show the user.

## concept.snapshot

Use it to save an image of a live variant, for the user to compare.

## layout.from_concept

Use it once, after the variant gate has passed and the chosen variant is named. It does not work before that.

## preview.serve

Use it to start one viewer for the scene directory, and give the user its URL. Each saved edit reloads the open viewer.

## preview.stop

Use it to stop the viewer when the gate has passed or the session ends. Tell the user first that the URL is going away.
