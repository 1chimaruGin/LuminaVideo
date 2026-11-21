/**
 * The Three.js side. Every primitive shape in the shot (every soldier's thigh, every elephant
 * leg, the set's boxes) is one instance of ONE shared unit geometry, so the whole shot draws in
 * about a dozen InstancedMeshes. Per frame we only rewrite instance matrices.
 *
 * Passes: ref (flat Workbench-like colours and a simple light), depth (near white → far black,
 * linear in view distance), normals (view space), masks (one flat colour per actor / crowd, or per
 * role), edges (outlines from depth and normal jumps).
 */
import {
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  FloatType,
  Fog,
  HemisphereLight,
  InstancedBufferAttribute,
  InstancedMesh,
  Matrix4,
  Mesh,
  MeshLambertMaterial,
  NearestFilter,
  OrthographicCamera,
  PCFSoftShadowMap,
  PerspectiveCamera,
  PlaneGeometry,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  TorusGeometry,
  Vector3,
  WebGLRenderer,
  WebGLRenderTarget,
  type Material,
} from 'three'
import { clusterIndex, type GltfMeshInfo, type GltfPoser } from '../gltf/asset'
import { poseGltf } from '../gltf/pose'
import { SKY, SUN, type Model, type Part, type Shape } from '../model'
import type { Plan } from '../plan'
import { evaluate, frameTime, type FrameState } from '../timeline'
import type { PassName } from '../types'

export type RenderPass = Exclude<PassName, 'first_frame' | 'last_frame'>

function unitGeometry(shape: Shape): BufferGeometry {
  switch (shape) {
    case 'box':
      return new BoxGeometry(1, 1, 1)
    case 'cyl':
      return new CylinderGeometry(1, 1, 1, 16)
    case 'cone':
      return new ConeGeometry(1, 1, 16)
    case 'sphere':
      return new SphereGeometry(1, 16, 12)
    case 'torus':
      return new TorusGeometry(1, 0.12, 8, 24).rotateX(Math.PI / 2)
    case 'plane':
      return new PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
  }
}

interface GMember {
  node?: string
  crowd?: number
  group?: number
  variant?: number
  member?: number
  mask: [number, number, number]
}

interface GSlot {
  model: Model
  poser: GltfPoser
  meshes: { mesh: InstancedMesh; info: GltfMeshInfo; pos?: Float32Array; nrm?: Float32Array; ref: MeshLambertMaterial }[]
  members: GMember[]
}

interface Batch {
  key: string
  shape: Shape
  glass: boolean
  mesh: InstancedMesh
  count: number
  colors: number[]
  masks: number[]
  subject: number[]
}

/** A static instance, or one driven per frame by a node or crowd member. */
interface Slot {
  batch: Batch
  index: number
  part: Part
}

const ZERO = new Matrix4().makeScale(0, 0, 0)
/** crowd level of detail: vertex-cluster cell (m) */
const LOD_CELL = 0.035

/** Distinct mask colours: golden-angle hues, fixed order. sRGB values. */
export function maskColor(i: number): [number, number, number] {
  const c = new Color().setHSL(((i * 137.508) % 360) / 360, 0.85, i % 2 ? 0.45 : 0.6, 'srgb-linear')
  return [c.r, c.g, c.b]
}

const VERT = /* glsl */ `
#include <common>
#include <logdepthbuf_pars_vertex>
attribute vec3 aMask;
attribute float aSubject;
varying vec3 vMask;
varying float vSubject;
varying float vViewZ;
varying vec3 vNormalV;
void main() {
  #include <beginnormal_vertex>
  #include <defaultnormal_vertex>
  #include <begin_vertex>
  #include <project_vertex>
  #include <logdepthbuf_vertex>
  vMask = aMask;
  vSubject = aSubject;
  vViewZ = -mvPosition.z;
  vNormalV = normalize(transformedNormal);
}`

const FRAG = /* glsl */ `
#include <common>
#include <logdepthbuf_pars_fragment>
uniform float uNear;
uniform float uFar;
varying vec3 vMask;
varying float vSubject;
varying float vViewZ;
varying vec3 vNormalV;
void main() {
  #include <logdepthbuf_fragment>
  vec3 n = normalize(vNormalV);
  if (!gl_FrontFacing) n = -n;
#if MODE == 0
  float d = clamp((vViewZ - uNear) / max(1e-6, uFar - uNear), 0.0, 1.0);
  gl_FragColor = vec4(vec3(1.0 - d), 1.0);
#elif MODE == 1
  gl_FragColor = vec4(vMask, 1.0);
#elif MODE == 2
  gl_FragColor = vec4(n * 0.5 + 0.5, 1.0);
#elif MODE == 3
  gl_FragColor = vec4(vViewZ, vSubject, 1.0, 1.0);
#else
  gl_FragColor = vec4(n, vViewZ);
#endif
}`

function auxMaterial(mode: number): ShaderMaterial {
  return new ShaderMaterial({
    vertexShader: VERT,
    fragmentShader: FRAG,
    defines: { MODE: mode },
    uniforms: { uNear: { value: 1 }, uFar: { value: 100 } },
  })
}

const EDGE_FRAG = /* glsl */ `
uniform sampler2D tGeo;
uniform vec2 uTexel;
varying vec2 vUv;
vec4 geo(vec2 uv) {
  vec4 g = texture2D(tGeo, uv);
  if (g.w <= 0.0) g = vec4(0.0, 0.0, 0.0, 1e5);
  return g;
}
void main() {
  vec4 c = geo(vUv);
  float e = 0.0;
  for (int i = -1; i <= 1; i++) {
    for (int j = -1; j <= 1; j++) {
      if (i == 0 && j == 0) continue;
      vec4 s = geo(vUv + vec2(float(i), float(j)) * uTexel);
      float dz = abs(s.w - c.w) / min(s.w, c.w);
      // background has no normal: only depth jumps (silhouettes) count against it
      float dn = (s.w > 9e4 || c.w > 9e4) ? 0.0 : 1.0 - dot(s.xyz, c.xyz);
      if (dz > 0.04 || dn > 0.35) e = 1.0;
    }
  }
  gl_FragColor = vec4(vec3(e), 1.0);
}`

const COPY_FRAG = /* glsl */ `
uniform sampler2D tSrc;
varying vec2 vUv;
void main() { gl_FragColor = vec4(texture2D(tSrc, vUv).rgb, 1.0); }`

const QUAD_VERT = /* glsl */ `
varying vec2 vUv;
void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`

export interface BuildStats {
  planMs?: number
  buildMs: number
  instances: number
  batches: number
  crowdMembers: number
}

export interface ViewOptions {
  shadows?: boolean
  logDepth?: boolean
}

export class PrevisView {
  readonly renderer: WebGLRenderer
  readonly scene = new Scene()
  readonly camera: PerspectiveCamera
  private batches = new Map<string, Batch>()
  private nodeSlots = new Map<string, Slot[]>()
  /** per crowd: per member: [slots of the body, slots of each held item] */
  private crowdSlots: { body: Slot[]; items: { socket: string; grip: number; gx: number; gz: number; slots: Slot[] }[] }[][] = []
  private sun = new DirectionalLight(0xffffff, 2.2)
  private fill = new DirectionalLight(0xffffff, 0.7)
  private hemi = new HemisphereLight(0xffffff, 0x8a7a66, 1.7)
  private refMat = new MeshLambertMaterial({ color: 0xffffff })
  private glassMat = new MeshLambertMaterial({ color: 0xffffff, transparent: true, opacity: 0.32, depthWrite: false })
  private aux = { depth: auxMaterial(0), masks: auxMaterial(1), normals: auxMaterial(2), fit: auxMaterial(3), geo: auxMaterial(4) }
  private target: WebGLRenderTarget
  private geoTarget: WebGLRenderTarget
  private quadScene = new Scene()
  private quadCam = new OrthographicCamera(-1, 1, 1, -1, 0, 1)
  private copyMat: ShaderMaterial
  private edgeMat: ShaderMaterial
  private sky: Color
  depthRange = { near: 1, far: 100 }
  frame: FrameState | null = null
  stats: BuildStats

  constructor(
    readonly plan: Plan,
    canvas: HTMLCanvasElement,
    readonly opts: ViewOptions = {},
  ) {
    const { width, height } = plan.doc
    this.renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true, logarithmicDepthBuffer: opts.logDepth !== false, powerPreference: 'high-performance' })
    this.renderer.setPixelRatio(1)
    this.renderer.setSize(width, height, false)
    this.renderer.shadowMap.enabled = opts.shadows !== false
    this.renderer.shadowMap.type = PCFSoftShadowMap
    this.camera = new PerspectiveCamera(40, width / height, 0.1, 8000)
    const rt = { type: FloatType, minFilter: NearestFilter, magFilter: NearestFilter, depthBuffer: true }
    this.target = new WebGLRenderTarget(width, height, rt)
    this.geoTarget = new WebGLRenderTarget(width, height, rt)
    this.copyMat = new ShaderMaterial({ vertexShader: QUAD_VERT, fragmentShader: COPY_FRAG, uniforms: { tSrc: { value: null } }, depthTest: false, depthWrite: false })
    this.edgeMat = new ShaderMaterial({
      vertexShader: QUAD_VERT,
      fragmentShader: EDGE_FRAG,
      uniforms: { tGeo: { value: this.geoTarget.texture }, uTexel: { value: [1 / width, 1 / height] } },
      depthTest: false,
      depthWrite: false,
    })
    const quad = new Mesh(new PlaneGeometry(2, 2), this.copyMat)
    quad.frustumCulled = false
    this.quadScene.add(quad)
    this.sky = new Color(SKY[plan.doc.world.sky ?? 'day'] ?? SKY.day)
    const t0 = performance.now()
    const counts = this.build()
    this.stats = { buildMs: performance.now() - t0, ...counts }
  }

  private batch(shape: Shape, glass: boolean): Batch {
    const key = glass ? `${shape}:glass` : shape
    let b = this.batches.get(key)
    if (!b) {
      b = { key, shape, glass, mesh: null as unknown as InstancedMesh, count: 0, colors: [], masks: [], subject: [] }
      this.batches.set(key, b)
    }
    return b
  }

  private reserve(parts: Part[], mask: [number, number, number], subject: number): Slot[] {
    return parts.map((part) => {
      const b = this.batch(part.shape, (part.alpha ?? 1) < 1)
      const index = b.count++
      const c = new Color(part.color)
      b.colors.push(c.r, c.g, c.b)
      b.masks.push(...mask)
      b.subject.push(subject)
      return { batch: b, index, part }
    })
  }

  private build(): Omit<BuildStats, 'buildMs' | 'planMs'> {
    const plan = this.plan
    const perRole = plan.doc.outputs.masks === 'per_role'
    const maskIds = new Map<string, [number, number, number]>()
    const maskOf = (key: string) => {
      let m = maskIds.get(key)
      if (!m) {
        m = maskColor(maskIds.size)
        maskIds.set(key, m)
      }
      return m
    }
    const black: [number, number, number] = [0, 0, 0]
    // statics
    const staticSlots: { slot: Slot; m: Matrix4 }[] = []
    for (const s of plan.statics) {
      const slots = this.reserve(s.model.parts, black, s.kind === 'scenery' ? 0.5 : 0)
      for (const slot of slots) staticSlots.push({ slot, m: s.matrix.clone().multiply(slot.part.m) })
    }
    for (const id of plan.order) {
      const n = plan.nodes.get(id)!
      if (!n.model.parts.length) continue
      this.nodeSlots.set(id, this.reserve(n.model.parts, maskOf(perRole ? n.role : n.top), 1))
    }
    let crowdMembers = 0
    for (const c of plan.crowds) {
      const per: (typeof this.crowdSlots)[number] = []
      for (const mb of c.members) {
        const g = c.groups[mb.group]!
        const mask = maskOf(perRole ? g.role : c.id)
        per.push({
          body: this.reserve(g.model.parts, mask, 1),
          items: g.items.map((it) => {
            const gs = it.model.sockets[it.gripName]?.at ?? [0, 0, 0]
            return { socket: it.socket, grip: gs[1], gx: gs[0], gz: gs[2], slots: this.reserve(it.model.parts, mask, 1) }
          }),
        })
      }
      crowdMembers += c.members.length
      this.crowdSlots.push(per)
    }
    // glTF models: one pose slot per actor, one per crowd group × phase variant
    for (const id of plan.order) {
      const n = plan.nodes.get(id)!
      if (n.model.gltf) this.addGltfSlot(n.model, [{ node: id, mask: maskOf(perRole ? n.role : n.top) }])
    }
    plan.crowds.forEach((c, ci) => {
      c.groups.forEach((g, gi) => {
        if (!g.model.gltf) return
        for (let v = 0; v < c.variants; v++) {
          const members = c.members.flatMap((mb, k) => (mb.group === gi && mb.variant === v ? [{ crowd: ci, group: gi, variant: v, member: k, mask: maskOf(perRole ? g.role : c.id) }] : []))
          if (members.length) this.addGltfSlot(g.model, members)
        }
      })
    })
    // meshes
    let instances = 0
    for (const b of this.batches.values()) {
      const geo = unitGeometry(b.shape)
      geo.setAttribute('aMask', new InstancedBufferAttribute(new Float32Array(b.masks), 3))
      geo.setAttribute('aSubject', new InstancedBufferAttribute(new Float32Array(b.subject), 1))
      const mesh = new InstancedMesh(geo, b.glass ? this.glassMat : this.refMat, b.count)
      mesh.instanceColor = new InstancedBufferAttribute(new Float32Array(b.colors), 3)
      for (let i = 0; i < b.count; i++) mesh.setMatrixAt(i, ZERO)
      mesh.frustumCulled = false
      mesh.castShadow = !b.glass && b.shape !== 'plane'
      mesh.receiveShadow = !b.glass
      b.mesh = mesh
      this.scene.add(mesh)
      instances += b.count
    }
    for (const { slot, m } of staticSlots) slot.batch.mesh.setMatrixAt(slot.index, m)
    // lights
    const sunSpec = { ...(SUN[plan.doc.world.sky ?? 'day'] ?? SUN.day!), ...(plan.doc.world.sun ?? {}) }
    const az = (sunSpec.azimuth * Math.PI) / 180
    const el = (sunSpec.elevation * Math.PI) / 180
    this.sunDir.set(Math.sin(az) * Math.cos(el), Math.sin(Math.max(el, 0.05)), Math.cos(az) * Math.cos(el)).normalize()
    this.scene.add(this.hemi, this.sun, this.sun.target, this.fill, this.fill.target)
    this.sun.castShadow = true
    this.sun.shadow.mapSize.set(2048, 2048)
    this.sun.shadow.bias = -0.0005
    this.sun.shadow.normalBias = 0.02
    if (plan.doc.world.fog) this.fogDist = plan.doc.world.fog
    this.fitShadow()
    return { instances, batches: this.batches.size, crowdMembers }
  }

  private sunDir = new Vector3(0, 1, 0)
  private fogDist = 0

  /** Fit the sun's shadow box round everything that moves, over the whole shot. */
  private fitShadow(): void {
    const doc = this.plan.doc
    const pts: Vector3[] = []
    for (const i of [0, Math.floor((doc.frames - 1) / 2), doc.frames - 1]) {
      const f = evaluate(this.plan, frameTime(doc, i))
      for (const nf of f.nodes.values()) pts.push(new Vector3().setFromMatrixPosition(nf.world))
      for (const c of f.crowds) for (const m of c.members) pts.push(new Vector3().setFromMatrixPosition(m))
    }
    const subj = pts
    const c = new Vector3()
    for (const p of subj) c.add(p)
    c.divideScalar(Math.max(1, subj.length))
    let r = 5
    for (const p of subj) r = Math.max(r, p.distanceTo(c) + 6)
    r = Math.min(r, 150)
    this.sun.position.copy(c).addScaledVector(this.sunDir, r * 2)
    this.sun.target.position.copy(c)
    const cam = this.sun.shadow.camera
    cam.left = -r
    cam.right = r
    cam.top = r
    cam.bottom = -r
    cam.near = 0.1
    cam.far = r * 4
    cam.updateProjectionMatrix()
  }

  private m = new Matrix4()
  private m2 = new Matrix4()

  /** Pose everything for scene time t. */
  setTime(t: number): FrameState {
    const f = evaluate(this.plan, t)
    this.frame = f
    const { m, m2 } = this
    for (const [id, slots] of this.nodeSlots) {
      const nf = f.nodes.get(id)!
      for (const s of slots) {
        if (!nf.visible) {
          s.batch.mesh.setMatrixAt(s.index, ZERO)
          continue
        }
        m.copy(nf.world)
        const bone = nf.bones[s.part.bone]
        if (bone) m.multiply(bone)
        m.multiply(s.part.m)
        s.batch.mesh.setMatrixAt(s.index, m)
      }
    }
    this.plan.crowds.forEach((c, ci) => {
      const cf = f.crowds[ci]!
      const slots = this.crowdSlots[ci]!
      c.members.forEach((mb, k) => {
        const posed = cf.posed[mb.group]![mb.variant]!
        const W = cf.members[k]!
        const ms = slots[k]!
        for (const s of ms.body) {
          m.copy(W)
          const bone = posed.bones[s.part.bone]
          if (bone) m.multiply(bone)
          m.multiply(s.part.m)
          s.batch.mesh.setMatrixAt(s.index, m)
        }
        for (const it of ms.items) {
          const frameM = posed.sockets[it.socket]
          const grip = posed.grip[it.socket] ?? it.grip
          m2.copy(W)
          if (frameM) m2.multiply(frameM)
          m2.multiply(this.m.makeTranslation(-it.gx, -grip, -it.gz))
          for (const s of it.slots) {
            const mm = m2.clone().multiply(s.part.m)
            s.batch.mesh.setMatrixAt(s.index, mm)
          }
        }
      })
    })
    for (const b of this.batches.values()) b.mesh.instanceMatrix.needsUpdate = true
    this.updateGltf(f)
    // camera
    const cam = f.camera
    this.camera.position.copy(cam.pos)
    this.camera.quaternion.copy(cam.quat)
    this.camera.fov = cam.fov
    this.camera.near = cam.near
    this.camera.far = 8000
    this.camera.updateProjectionMatrix()
    this.camera.updateMatrixWorld()
    // the fill light comes from over the camera's shoulder
    const back = new Vector3(0, 0, 1).applyQuaternion(cam.quat)
    this.fill.position.copy(cam.pos).add(back.multiplyScalar(5)).add(new Vector3(0, 6, 0))
    this.fill.target.position.copy(cam.pos).add(new Vector3(0, 0, -10).applyQuaternion(cam.quat))
    return f
  }

  setFrame(i: number): FrameState {
    return this.setTime(frameTime(this.plan.doc, i))
  }

  private useMaterial(mat: Material | null): void {
    for (const b of this.batches.values()) {
      b.mesh.material = mat ?? (b.glass ? this.glassMat : this.refMat)
      b.mesh.visible = mat === null || !b.glass
    }
    for (const sl of this.gltfSlots)
      for (const gm of sl.meshes) {
        gm.mesh.material = mat ?? gm.ref
        gm.mesh.visible = mat === null || gm.info.alpha >= 1
      }
  }

  private gltfSlots: GSlot[] = []
  /** triangles per crowd member after LOD (for stats) */
  lodTris = 0

  /** A pose slot for a glTF model: its own poser; skinned meshes get their own geometry, baked
   *  every frame and drawn once per member sharing the pose. */
  private addGltfSlot(model: Model, members: GMember[]): void {
    const asset = model.gltf!
    const poser = asset.poser()
    // crowds draw a lighter mesh (vertex clustering on the bind pose); single actors keep it all
    const lod = members.length > 1 || members[0]?.crowd !== undefined
    if (lod) poser.sample(undefined, 0)
    const meshes = asset.meshes.map((info, i) => {
      const src = info.geometry
      const geo = new BufferGeometry()
      geo.setIndex(src.index)
      if (lod && info.skinned) {
        const n = src.attributes.position!.count
        const rest = new Float32Array(n * 3)
        poser.bake(i, rest, new Float32Array(n * 3))
        const ix = clusterIndex(info, rest, LOD_CELL)
        if (ix) geo.setIndex(new BufferAttribute(ix, 1))
        this.lodTris += (ix?.length ?? 0) / 3
      }
      for (const [k, a] of Object.entries(src.attributes)) if (!['position', 'normal', 'skinIndex', 'skinWeight'].includes(k)) geo.setAttribute(k, a)
      let pos: Float32Array | undefined
      let nrm: Float32Array | undefined
      if (info.skinned) {
        pos = new Float32Array(src.attributes.position!.count * 3)
        nrm = new Float32Array(src.attributes.position!.count * 3)
        geo.setAttribute('position', new BufferAttribute(pos, 3))
        geo.setAttribute('normal', new BufferAttribute(nrm, 3))
      } else {
        geo.setAttribute('position', src.attributes.position!)
        if (src.attributes.normal) geo.setAttribute('normal', src.attributes.normal)
        else geo.computeVertexNormals()
      }
      const masks = new Float32Array(members.length * 3)
      members.forEach((m, k) => masks.set(m.mask, k * 3))
      geo.setAttribute('aMask', new InstancedBufferAttribute(masks, 3))
      geo.setAttribute('aSubject', new InstancedBufferAttribute(new Float32Array(members.length).fill(1), 1))
      const tint = model.tint?.[info.slot]
      const ref = new MeshLambertMaterial({
        color: tint ?? (info.map ? '#ffffff' : info.color),
        map: info.map ?? null,
        transparent: info.alpha < 1,
        opacity: info.alpha,
      })
      if (info.map && !tint) ref.color.set(info.color)
      const mesh = new InstancedMesh(geo, ref, members.length)
      mesh.frustumCulled = false
      mesh.castShadow = info.alpha >= 1
      mesh.receiveShadow = true
      for (let k = 0; k < members.length; k++) mesh.setMatrixAt(k, ZERO)
      this.scene.add(mesh)
      return { mesh, info, pos, nrm, ref }
    })
    this.gltfSlots.push({ model, poser, meshes, members })
  }

  private updateGltf(f: FrameState): void {
    const m = new Matrix4()
    for (const sl of this.gltfSlots) {
      const first = sl.members[0]!
      const state = first.node ? f.nodes.get(first.node)?.gltf : f.crowds[first.crowd!]?.posed[first.group!]?.[first.variant!]?.gltf
      if (!state) continue
      poseGltf(sl.model, sl.model.gltf!, sl.poser, state)
      sl.meshes.forEach((gm, i) => {
        if (gm.info.skinned && sl.poser.bake(i, gm.pos!, gm.nrm!)) {
          gm.mesh.geometry.attributes.position!.needsUpdate = true
          gm.mesh.geometry.attributes.normal!.needsUpdate = true
        }
        const local = gm.info.skinned ? null : sl.poser.meshMatrix(i)
        sl.members.forEach((mb, k) => {
          let world: Matrix4 | null
          if (mb.node) {
            const nf = f.nodes.get(mb.node)!
            world = nf.visible ? nf.world : null
          } else world = f.crowds[mb.crowd!]!.members[mb.member!]!
          if (!world) {
            gm.mesh.setMatrixAt(k, ZERO)
            return
          }
          m.copy(world)
          if (local) m.multiply(local)
          gm.mesh.setMatrixAt(k, m)
        })
        gm.mesh.instanceMatrix.needsUpdate = true
      })
    }
  }

  /** Fit depth near/far to what the camera sees: near = the closest visible surface, far = the
   *  farthest actor, crowd member or piece of scenery (the set and the ground beyond go black). */
  fitDepth(frames?: number[]): { near: number; far: number } {
    const doc = this.plan.doc
    const given = doc.outputs.depth
    const list = frames ?? [0, Math.floor((doc.frames - 1) / 2), doc.frames - 1]
    const w = 320
    const h = Math.max(2, Math.round((w * doc.height) / doc.width))
    const rt = new WebGLRenderTarget(w, h, { type: FloatType, minFilter: NearestFilter, magFilter: NearestFilter })
    const buf = new Float32Array(w * h * 4)
    let near: number
    let subjNear = Infinity
    let mid = 0
    let far = 0
    const all: number[] = []
    for (const i of list) {
      this.setFrame(i)
      this.useMaterial(this.aux.fit)
      this.scene.background = null
      this.renderer.setRenderTarget(rt)
      this.renderer.setClearColor(0x000000, 0)
      this.renderer.clear()
      this.renderer.render(this.scene, this.camera)
      this.renderer.readRenderTargetPixels(rt, 0, 0, w, h, buf)
      this.renderer.setRenderTarget(null)
      const subj: number[] = []
      const min = this.camera.near * 0.99
      for (let k = 0; k < w * h; k++) {
        if (buf[k * 4 + 2]! < 0.5) continue
        const z = buf[k * 4]!
        if (!(z > min)) continue
        all.push(z)
        if (buf[k * 4 + 1]! > 0.75) subj.push(z)
      }
      subj.sort((a, b) => a - b)
      if (subj.length) {
        far = Math.max(far, subj[Math.floor((subj.length - 1) * 0.995)]!)
        subjNear = Math.min(subjNear, subj[Math.floor((subj.length - 1) * 0.001)]!)
        mid = Math.max(mid, subj[Math.floor((subj.length - 1) * 0.5)]!)
      }
    }
    rt.dispose()
    all.sort((a, b) => a - b)
    // near: the closest surface, ignoring stray single pixels
    near = all.length ? all[Math.floor((all.length - 1) * 0.001)]! : 0.1
    if (!far) far = all.length ? all[Math.floor((all.length - 1) * 0.98)]! : 100
    else if (Number.isFinite(subjNear)) {
      // spend the grey levels on the subjects, with room round them (at least 35 % of their
      // distance each side) so the ground under them still reads as a slope
      const pad = Math.max((far - subjNear) * 0.5, 0.35 * mid)
      near = Math.max(near, subjNear - pad)
      far = Math.max(far * 1.05, far + 0.35 * mid)
    }
    near = given?.near ?? near * 0.97
    far = given?.far ?? far
    if (far <= near) far = near * 2
    this.depthRange = { near, far }
    this.useMaterial(null)
    return this.depthRange
  }

  render(pass: RenderPass): void {
    const r = this.renderer
    if (pass === 'ref') {
      this.useMaterial(null)
      this.scene.background = this.sky
      this.scene.fog = this.fogDist ? new Fog(this.sky, this.fogDist * 0.3, this.fogDist) : null
      this.hemi.visible = this.sun.visible = this.fill.visible = true
      r.setRenderTarget(null)
      r.render(this.scene, this.camera)
      return
    }
    this.scene.fog = null
    this.scene.background = new Color(0, 0, 0)
    if (pass === 'edges') {
      // no background: empty pixels must stay w = 0 (nothing there), not a surface at 1 m
      this.scene.background = null
      this.useMaterial(this.aux.geo)
      r.setRenderTarget(this.geoTarget)
      r.setClearColor(0x000000, 0)
      r.clear()
      r.render(this.scene, this.camera)
      ;(this.quadScene.children[0] as Mesh).material = this.edgeMat
    } else {
      const mat = pass === 'depth' ? this.aux.depth : pass === 'masks' ? this.aux.masks : this.aux.normals
      mat.uniforms.uNear!.value = this.depthRange.near
      mat.uniforms.uFar!.value = this.depthRange.far
      this.useMaterial(mat)
      r.setRenderTarget(this.target)
      r.setClearColor(0x000000, 1)
      r.clear()
      r.render(this.scene, this.camera)
      this.copyMat.uniforms.tSrc!.value = this.target.texture
      ;(this.quadScene.children[0] as Mesh).material = this.copyMat
    }
    r.setRenderTarget(null)
    r.render(this.quadScene, this.quadCam)
    this.useMaterial(null)
  }

  /** Compile every shader up front (counted in the build time, not the first frame). */
  compile(): void {
    for (const mat of [null, this.aux.depth, this.aux.masks, this.aux.normals, this.aux.geo, this.aux.fit]) {
      this.useMaterial(mat)
      this.renderer.compile(this.scene, this.camera)
    }
    this.useMaterial(null)
  }

  dispose(): void {
    this.renderer.dispose()
    this.target.dispose()
    this.geoTarget.dispose()
  }
}

