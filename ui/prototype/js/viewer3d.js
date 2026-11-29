// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The 3D view: three.js over a version's GLB. Meshes carry the instance name `<PN> <title>` that
// versions/vN/part-map.json records, so picking resolves a mesh to a part number. The production viewer
// reads the kernel's per-face GLB (design plan, D-21); this prototype selects per part.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const loader = new GLTFLoader();
const PN = /GHA-\d{4}/;
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** The part number a picked object belongs to: the nearest ancestor whose name carries one. */
export function partOf(object) {
  for (let o = object; o; o = o.parent) {
    const match = o.name?.match(PN);
    if (match) return match[0];
  }
  return null;
}

export class View {
  constructor(container, { camera, onPick, label }) {
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.domElement.setAttribute("role", "img");
    this.renderer.domElement.setAttribute("aria-label", label);
    container.append(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a80, 2.2));
    const key = new THREE.DirectionalLight(0xffffff, 1.6);
    key.position.set(1, 2, 1.5);
    this.scene.add(key);
    this.camera = camera;
    this.root = null;
    this.parts = new Map(); // PN -> [mesh]
    this.onPick = onPick;
    this.bindPick();
    new ResizeObserver(() => this.resize()).observe(container);
  }

  bindPick() {
    const ray = new THREE.Raycaster();
    let down = null;
    const el = this.renderer.domElement;
    el.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
    el.addEventListener("pointerup", (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return; // a drag orbits
      const r = el.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
        -((e.clientY - r.top) / r.height) * 2 + 1), this.camera);
      const hit = ray.intersectObjects(this.root ? [this.root] : [], true).find((x) => x.object.visible);
      this.onPick(hit ? partOf(hit.object) : null);
    });
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.container;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  /** Load a GLB into this view, replacing the last one. The camera is shared and left where it is. */
  async load(url) {
    const gltf = await loader.loadAsync(url);
    if (this.root) this.scene.remove(this.root);
    this.root = gltf.scene;
    this.parts = new Map();
    this.root.traverse((o) => {
      if (!o.isMesh) return;
      const pn = partOf(o);
      o.userData.pn = pn;
      o.userData.base = o.material;
      if (pn) this.parts.set(pn, [...(this.parts.get(pn) || []), o]);
    });
    this.scene.add(this.root);
    return this.root;
  }

  /** Paint every mesh: `look(pn)` returns {color, opacity, visible} or null for the GLB's own material. */
  paint(look) {
    for (const [pn, meshes] of this.parts) {
      const spec = look(pn);
      for (const mesh of meshes) {
        mesh.visible = spec?.visible ?? true;
        if (!spec || (!spec.color && spec.opacity === undefined)) {
          mesh.material = mesh.userData.base;
          continue;
        }
        mesh.material = new THREE.MeshStandardMaterial({
          color: spec.color ? new THREE.Color(spec.color) : mesh.userData.base.color,
          transparent: spec.opacity !== undefined && spec.opacity < 1, opacity: spec.opacity ?? 1,
          depthWrite: (spec.opacity ?? 1) >= 1, metalness: 0.1, roughness: 0.7,
          emissive: spec.emissive ? new THREE.Color(spec.emissive) : new THREE.Color(0),
          emissiveIntensity: spec.emissive ? 0.35 : 0,
        });
      }
    }
  }

  render() { this.renderer.render(this.scene, this.camera); }
  dispose() { this.renderer.dispose(); this.renderer.forceContextLoss(); this.renderer.domElement.remove(); }
}

/** Load a GLB scene without a renderer (the overlay's removed parts). */
export async function loadScene(url) {
  return (await loader.loadAsync(url)).scene;
}

/** One or two views over one camera and one set of orbit controls. */
export class Stage {
  constructor(host, { onPick }) {
    this.host = host;
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.0005, 50);
    this.views = [];
    this.onPick = onPick;
    this.fitted = false;
    this.controls = null;
    const loop = () => {
      this.controls?.update();
      for (const v of this.views) v.render();
      this.frame = requestAnimationFrame(loop);
    };
    loop();
  }

  setViews(labels) {
    for (const v of this.views) v.dispose();
    this.controls?.dispose();
    this.host.replaceChildren();
    this.views = labels.map((label) => {
      const cell = document.createElement("div");
      cell.className = "view";
      const tag = document.createElement("span");
      tag.className = "tag label";
      tag.textContent = label;
      cell.append(tag);
      this.host.append(cell);
      return new View(cell, { camera: this.camera, onPick: this.onPick, label: `3D view, ${label}` });
    });
    this.controls = new OrbitControls(this.camera, this.views[0].renderer.domElement);
    this.controls.enableDamping = true;
    for (const v of this.views.slice(1)) v.renderer.domElement.addEventListener("pointerdown", () => {
      this.controls.dispose();
      this.controls = new OrbitControls(this.camera, v.renderer.domElement);
      this.controls.target.copy(this.target || new THREE.Vector3());
    });
    if (this.target) this.controls.target.copy(this.target);
  }

  /** Frame the model once; a later load keeps the camera (the hot-swap rule). */
  fit(force = false) {
    const root = this.views[0]?.root;
    if (!root || (this.fitted && !force)) return;
    const box = new THREE.Box3().setFromObject(root);
    const size = box.getSize(new THREE.Vector3()).length();
    const centre = box.getCenter(new THREE.Vector3());
    this.camera.position.copy(centre).add(new THREE.Vector3(0.9, 0.6, 1.1).multiplyScalar(size));
    this.camera.near = size / 200;
    this.camera.far = size * 20;
    this.camera.updateProjectionMatrix();
    this.target = centre;
    this.controls.target.copy(centre);
    this.fitted = true;
  }

  /** Aim at one part without moving the camera's distance. */
  focus(pn) {
    const meshes = this.views[0]?.parts.get(pn);
    if (!meshes) return;
    const box = new THREE.Box3();
    for (const m of meshes) box.expandByObject(m);
    const centre = box.getCenter(new THREE.Vector3());
    this.camera.position.add(centre.clone().sub(this.controls.target));
    this.controls.target.copy(centre);
    this.target = centre;
  }

  capture() { return this.views[0].renderer.domElement.toDataURL("image/png"); }
}

export const colours = () => ({
  select: css("--sl-color-accent") || "#1b4b9b", added: css("--bh-added"), removed: css("--bh-removed"),
  changed: css("--bh-changed"), ghost: css("--sl-color-gray-4") || "#878b93",
});
