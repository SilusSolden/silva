(() => {
  const canvas = document.getElementById("view");
  const status = document.getElementById("status");
  const gl = canvas.getContext("webgl", {
    antialias: true,
    alpha: false,
    depth: true,
    stencil: true,
    desynchronized: true,
    powerPreference: "high-performance",
  });
  if (!gl) {
    status.textContent = "This browser has no WebGL view.";
    return;
  }

  const GRID = 48;
  const MAX_TEXTURE = 1024;
  const MAX_LIVE_VIDEOS = 2;
  const frameMs = 1000 / 60;
  const pixelScale = Math.min(window.devicePixelRatio || 1, 1.5);
  const seatY = 0.11;
  let frameDirty = true;
  let batchDirty = true;
  let tool = "look";
  let grab = null;
  const batches = [];
  const layerOn = {
    electrical: true,
    plumbing: true,
    gas: true,
    cords: true,
    topsoil: true,
    clay: true,
    water: true,
    bedrock: true,
  };
  let roofSouth = null;

  const vs = `
    attribute vec3 aPos;
    attribute vec2 aUv;
    attribute vec3 aColor;
    uniform mat4 uMvp;
    varying vec2 vUv;
    varying vec3 vColor;
    varying vec3 vWorld;
    void main() {
      vUv = aUv;
      vColor = aColor;
      vWorld = aPos;
      gl_Position = uMvp * vec4(aPos, 1.0);
    }`;
  const fs = `
    precision mediump float;
    varying vec2 vUv;
    varying vec3 vColor;
    varying vec3 vWorld;
    uniform sampler2D uTex;
    uniform float uUseTex;
    uniform float uClip;
    uniform float uAlpha;
    uniform float uCutOn;
    uniform float uCutAxis;
    uniform float uCut;
    uniform float uFlip;
    uniform float uGlow;
    uniform float uEdge;
    void main() {
      if (vWorld.y > uClip) discard;
      float coord = vWorld.x;
      if (uCutAxis > 0.5 && uCutAxis < 1.5) coord = vWorld.y;
      if (uCutAxis >= 1.5) coord = vWorld.z;
      if (uCutOn > 0.5) {
        float side = coord - uCut;
        if (uFlip > 0.5) side = -side;
        if (side > 0.001) discard;
      }
      vec3 color = vColor;
      if (uUseTex > 0.5) color *= texture2D(uTex, vUv).rgb;
      if (uGlow > 0.5 && abs(coord - uCut) < uEdge) color = mix(color, vec3(0.72, 0.96, 1.0), 0.9);
      gl_FragColor = vec4(color, uAlpha);
    }`;

  function shader(type, source) {
    const item = gl.createShader(type);
    gl.shaderSource(item, source);
    gl.compileShader(item);
    return item;
  }
  const program = gl.createProgram();
  gl.attachShader(program, shader(gl.VERTEX_SHADER, vs));
  gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(program);
  gl.useProgram(program);
  const loc = {
    pos: gl.getAttribLocation(program, "aPos"),
    uv: gl.getAttribLocation(program, "aUv"),
    color: gl.getAttribLocation(program, "aColor"),
    mvp: gl.getUniformLocation(program, "uMvp"),
    tex: gl.getUniformLocation(program, "uTex"),
    useTex: gl.getUniformLocation(program, "uUseTex"),
    clip: gl.getUniformLocation(program, "uClip"),
    alpha: gl.getUniformLocation(program, "uAlpha"),
    cutOn: gl.getUniformLocation(program, "uCutOn"),
    cutAxis: gl.getUniformLocation(program, "uCutAxis"),
    cut: gl.getUniformLocation(program, "uCut"),
    flip: gl.getUniformLocation(program, "uFlip"),
    glow: gl.getUniformLocation(program, "uGlow"),
    edge: gl.getUniformLocation(program, "uEdge"),
  };
  const hasStencil = Boolean(gl.getContextAttributes() && gl.getContextAttributes().stencil);
  const capPositions = new Float32Array(12);
  const capColors = new Float32Array(12);
  const capPosBuf = gl.createBuffer();
  const capColorBuf = gl.createBuffer();
  const capUvBuf = gl.createBuffer();
  const capIndexBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, capUvBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(8), gl.STATIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, capIndexBuf);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array([0, 1, 2, 0, 2, 3]), gl.STATIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, capPosBuf);
  gl.bufferData(gl.ARRAY_BUFFER, capPositions, gl.DYNAMIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, capColorBuf);
  gl.bufferData(gl.ARRAY_BUFFER, capColors, gl.DYNAMIC_DRAW);

  let plywoodTex = null;
  const blank = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, blank);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));

  let objects = [];
  const scenes = [];
  let activeScene = null;
  let nextSceneId = 1;
  const renderBudget = 768 * 1024 * 1024;
  const keys = new Set();
  let clip = 8;
  let cutOn = false;
  let cutAxis = 0;
  let cutValue = 1.62;
  let cutPercent = 100;
  let cutFlip = false;
  let cutEdge = 0.015;
  let orbitTarget = { x: 0, y: 1.2, z: 0 };
  const FOOT = 0.3048;
  const HALF = 5 * FOOT;
  let mode = "orbit";
  let liveVideos = 0;
  let dropCount = 0;
  const floorTop = 0.12;
  const standHeight = floorTop + 1.62;
  const sneakHeight = floorTop + 1.32;
  const eye = { x: -0.59, y: standHeight, z: -2.15 };
  let velocityY = 0;
  let onGround = true;
  let yaw = Math.PI;
  let pitch = 0;
  let orbitYaw = Math.PI - 0.45;
  let orbitPitch = 1.02;
  let orbitDist = 5.4;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  let lastFrame = 0;

  function lookVector() {
    const cp = Math.cos(pitch);
    return { x: Math.sin(yaw) * cp, y: Math.sin(pitch), z: -Math.cos(yaw) * cp };
  }

  function matIdentity() {
    return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  }

  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let col = 0; col < 4; col += 1) {
      for (let row = 0; row < 4; row += 1) {
        out[col * 4 + row] =
          a[row] * b[col * 4] +
          a[4 + row] * b[col * 4 + 1] +
          a[8 + row] * b[col * 4 + 2] +
          a[12 + row] * b[col * 4 + 3];
      }
    }
    return out;
  }

  function perspective(aspect) {
    const f = 1 / Math.tan((55 * Math.PI) / 360);
    const near = 0.08;
    const far = 200;
    const nf = 1 / (near - far);
    const out = matIdentity();
    out[0] = f / aspect;
    out[5] = f;
    out[10] = (far + near) * nf;
    out[11] = -1;
    out[14] = 2 * far * near * nf;
    out[15] = 0;
    return out;
  }

  function lookAt(eyePos, target) {
    let fx = target.x - eyePos.x;
    let fy = target.y - eyePos.y;
    let fz = target.z - eyePos.z;
    let len = Math.hypot(fx, fy, fz) || 1;
    fx /= len; fy /= len; fz /= len;
    let rx = -fz;
    let ry = 0;
    let rz = fx;
    len = Math.hypot(rx, ry, rz) || 1;
    rx /= len; ry /= len; rz /= len;
    const ux = ry * fz - rz * fy;
    const uy = rz * fx - rx * fz;
    const uz = rx * fy - ry * fx;
    const out = matIdentity();
    out[0] = rx; out[4] = ry; out[8] = rz;
    out[1] = ux; out[5] = uy; out[9] = uz;
    out[2] = -fx; out[6] = -fy; out[10] = -fz;
    out[12] = -(rx * eyePos.x + ry * eyePos.y + rz * eyePos.z);
    out[13] = -(ux * eyePos.x + uy * eyePos.y + uz * eyePos.z);
    out[14] = fx * eyePos.x + fy * eyePos.y + fz * eyePos.z;
    return out;
  }

  function cameraMvp() {
    const aspect = canvas.width / Math.max(1, canvas.height);
    const proj = perspective(aspect);
    let view;
    if (mode === "walk") {
      const look = lookVector();
      view = lookAt(eye, { x: eye.x + look.x, y: eye.y + look.y, z: eye.z + look.z });
    } else {
      view = lookAt(orbitEye(), orbitTarget);
    }
    return multiply(proj, view);
  }

  function orbitEye() {
    const cp = Math.cos(orbitPitch);
    return {
      x: orbitTarget.x + Math.sin(orbitYaw) * cp * orbitDist,
      y: orbitTarget.y + Math.sin(orbitPitch) * orbitDist,
      z: orbitTarget.z + Math.cos(orbitYaw) * cp * orbitDist,
    };
  }

  function measureMesh(mesh) {
    const values = mesh.positions;
    if (!values.length) return;
    const min = [values[0], values[1], values[2]];
    const max = [values[0], values[1], values[2]];
    for (let index = 3; index < values.length; index += 3) {
      for (let axis = 0; axis < 3; axis += 1) {
        const value = values[index + axis];
        if (value < min[axis]) min[axis] = value;
        if (value > max[axis]) max[axis] = value;
      }
    }
    mesh.bounds = { min, max };
  }

  function sectionColor(mesh) {
    if (mesh.useTex && mesh.kind !== "picture" && mesh.kind !== "video") return [0.58, 0.4, 0.24];
    const colors = mesh.colors;
    if (!colors.length) return [0.45, 0.48, 0.52];
    let red = 0;
    let green = 0;
    let blue = 0;
    let count = 0;
    const step = Math.max(3, Math.floor(colors.length / 24) * 3);
    for (let index = 0; index < colors.length; index += step) {
      red += colors[index];
      green += colors[index + 1];
      blue += colors[index + 2];
      count += 1;
    }
    return [red / count, green / count, blue / count];
  }

  function addObject(spec) {
    const mesh = {
      positions: new Float32Array(spec.positions),
      uvs: new Float32Array(spec.uvs),
      colors: new Float32Array(spec.colors),
      indices: new Uint16Array(spec.indices),
      texture: spec.texture || blank,
      useTex: spec.useTex ? 1 : 0,
      alpha: spec.alpha == null ? 1 : spec.alpha,
      layer: spec.layer || "",
      kind: spec.kind || "mesh",
      name: spec.name || "mesh",
      video: spec.video || null,
      meta: spec.meta || null,
      lines: Boolean(spec.lines),
      live: Boolean(spec.live),
      dynamic: Boolean(spec.dynamic),
      item: Boolean(spec.item) || spec.kind === "picture" || spec.kind === "video",
      seat: spec.seat || ((spec.kind === "picture" || spec.kind === "video") ? "floor" : ""),
      batched: false,
    };
    frameDirty = true;
    batchDirty = true;
    measureMesh(mesh);
    mesh.capColor = sectionColor(mesh);
    mesh.posBuf = gl.createBuffer();
    mesh.uvBuf = gl.createBuffer();
    mesh.colorBuf = gl.createBuffer();
    mesh.indexBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.uvBuf);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.uvs, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.colorBuf);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.colors, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mesh.indexBuf);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW);
    objects.push(mesh);
    return mesh;
  }

  function paintBox(center, size, color, kind, layerName, label) {
    const [cx, cy, cz] = center;
    const [hx, hy, hz] = [size[0] * 0.5, size[1] * 0.5, size[2] * 0.5];
    const corners = [
      [cx - hx, cy - hy, cz - hz], [cx + hx, cy - hy, cz - hz], [cx + hx, cy + hy, cz - hz], [cx - hx, cy + hy, cz - hz],
      [cx - hx, cy - hy, cz + hz], [cx + hx, cy - hy, cz + hz], [cx + hx, cy + hy, cz + hz], [cx - hx, cy + hy, cz + hz],
    ];
    const faces = [0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6, 0, 4, 5, 0, 5, 1, 3, 2, 6, 3, 6, 7, 1, 5, 6, 1, 6, 2, 0, 3, 7, 0, 7, 4];
    const positions = [];
    const uvs = [];
    const colors = [];
    faces.forEach((index) => {
      positions.push(...corners[index]);
      uvs.push(0, 0);
      colors.push(...color);
    });
    const mesh = addObject({
      positions,
      uvs,
      colors,
      indices: faces.map((_, index) => index),
      kind,
      name: label || layerName || kind,
      layer: layerName || "",
      alpha: kind === "layer" ? 0.42 : 1,
      meta: { center, size, color, kind },
    });
    return mesh;
  }

  function ground() {
    const positions = [];
    const colors = [];
    for (let i = -20; i <= 20; i += 2) {
      positions.push(-20, 0.02, i, 20, 0.02, i, i, 0.02, -20, i, 0.02, 20);
      for (let n = 0; n < 4; n += 1) colors.push(0.25, 0.28, 0.34);
    }
    const count = positions.length / 3;
    addObject({
      positions,
      uvs: new Array(count * 2).fill(0),
      colors,
      indices: [...Array(count).keys()],
      kind: "ground",
      name: "ground",
      lines: true,
    });
  }

  function shade(color, amount) {
    return color.map((channel) => Math.max(0, Math.min(1, channel + amount)));
  }

  function MeshBuilder() {
    this.positions = [];
    this.uvs = [];
    this.colors = [];
    this.indices = [];
    this.parts = [];
  }

  MeshBuilder.prototype.box = function box(center, size, color, role, material) {
    const plywood = material === "plywood";
    if (plywood) this.textured = true;
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const [hx, hy, hz] = [sx * 0.5, sy * 0.5, sz * 0.5];
    const corners = [
      [cx - hx, cy - hy, cz - hz], [cx + hx, cy - hy, cz - hz], [cx + hx, cy + hy, cz - hz], [cx - hx, cy + hy, cz - hz],
      [cx - hx, cy - hy, cz + hz], [cx + hx, cy - hy, cz + hz], [cx + hx, cy + hy, cz + hz], [cx - hx, cy + hy, cz + hz],
    ];
    const groups = [
      { ids: [0, 1, 2, 0, 2, 3], axis: 2, span: sz },
      { ids: [4, 6, 5, 4, 7, 6], axis: 2, span: sz },
      { ids: [0, 4, 5, 0, 5, 1], axis: 1, span: sy },
      { ids: [3, 2, 6, 3, 6, 7], axis: 1, span: sy },
      { ids: [1, 5, 6, 1, 6, 2], axis: 0, span: sx },
      { ids: [0, 3, 7, 0, 7, 4], axis: 0, span: sx },
    ];
    const thinAxis = sx <= sy && sx <= sz ? 0 : sy <= sz ? 1 : 2;
    const wrap = (value, span) => {
      const turned = value % span;
      return turned < 0 ? turned + span : turned;
    };
    let vertex = this.positions.length / 3;
    groups.forEach((group) => {
      const face = plywood && group.axis === thinAxis;
      const tangents = [0, 1, 2].filter((axis) => axis !== group.axis);
      group.ids.forEach((index) => {
        const corner = corners[index];
        this.positions.push(...corner);
        if (!plywood) {
          this.uvs.push(0.012, 0.012);
        } else if (face) {
          const across = wrap(corner[tangents[0]], 2.44) / 2.44;
          const along = wrap(corner[tangents[1]], 1.22) / 1.22;
          this.uvs.push(0.05 + across * 0.9, 0.11 + along * 0.58);
        } else {
          const along = wrap(corner[tangents[0]], 1.22) / 1.22;
          const origin = center[group.axis] - group.span * 0.5;
          const across = (corner[group.axis] - origin) / Math.max(group.span, 0.001);
          this.uvs.push(0.05 + along * 0.9, 0.84 + Math.max(0, Math.min(1, across)) * 0.12);
        }
        this.colors.push(...color);
        this.indices.push(vertex);
        vertex += 1;
      });
    });
    this.parts.push({ role, center, size, color, material: material || "" });
  };

  MeshBuilder.prototype.cornerBox = function cornerBox(corners, color) {
    const groups = [
      [0, 1, 2, 0, 2, 3],
      [4, 6, 5, 4, 7, 6],
      [0, 4, 5, 0, 5, 1],
      [3, 2, 6, 3, 6, 7],
      [1, 5, 6, 1, 6, 2],
      [0, 3, 7, 0, 7, 4],
    ];
    let vertex = this.positions.length / 3;
    groups.forEach((ids) => {
      ids.forEach((index) => {
        this.positions.push(...corners[index]);
        this.uvs.push(0.012, 0.012);
        this.colors.push(...color);
        this.indices.push(vertex);
        vertex += 1;
      });
    });
  };

  MeshBuilder.prototype.beam = function beam(a, b, width, depth, color, role) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const dz = b[2] - a[2];
    const len = Math.hypot(dx, dy, dz) || 1;
    const dir = [dx / len, dy / len, dz / len];
    let rx = -dir[2];
    let ry = 0;
    let rz = dir[0];
    let reach = Math.hypot(rx, ry, rz);
    if (reach < 1e-4) {
      rx = 1;
      ry = 0;
      rz = 0;
      reach = 1;
    }
    rx /= reach;
    ry /= reach;
    rz /= reach;
    const ux = ry * dir[2] - rz * dir[1];
    const uy = rz * dir[0] - rx * dir[2];
    const uz = rx * dir[1] - ry * dir[0];
    const hx = len * 0.5;
    const hy = depth * 0.5;
    const hz = width * 0.5;
    const c = [(a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5];
    const signs = [
      [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
      [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1],
    ];
    const corners = signs.map(([sx, sy, sz]) => [
      c[0] + dir[0] * sx * hx + ux * sy * hy + rx * sz * hz,
      c[1] + dir[1] * sx * hx + uy * sy * hy + ry * sz * hz,
      c[2] + dir[2] * sx * hx + uz * sy * hy + rz * sz * hz,
    ]);
    this.cornerBox(corners, color);
    this.parts.push({ role, color });
  };

  MeshBuilder.prototype.slab = function slab(points, thick, color, role) {
    const a = points[0];
    const b = points[1];
    const c = points[2];
    let nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]);
    let ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]);
    let nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    const len = Math.hypot(nx, ny, nz) || 1;
    if (ny < 0) {
      nx = -nx;
      ny = -ny;
      nz = -nz;
    }
    nx /= len;
    ny /= len;
    nz /= len;
    const top = points.map((point) => point.slice());
    const bottom = top.map((point) => [point[0] - nx * thick, point[1] - ny * thick, point[2] - nz * thick]);
    const push = (p, q, r) => {
      [p, q, r].forEach((point) => {
        this.positions.push(...point);
        this.uvs.push(0.012, 0.012);
        this.colors.push(...color);
      });
      const vertex = this.positions.length / 3 - 3;
      this.indices.push(vertex, vertex + 1, vertex + 2);
    };
    if (top.length === 3) {
      push(top[0], top[1], top[2]);
      push(bottom[0], bottom[2], bottom[1]);
      for (let index = 0; index < 3; index += 1) {
        const next = (index + 1) % 3;
        push(top[index], bottom[index], bottom[next]);
        push(top[index], bottom[next], top[next]);
      }
    } else {
      this.cornerBox(top.concat(bottom), color);
    }
    this.parts.push({ role, color });
    return [nx, ny, nz];
  };

  MeshBuilder.prototype.finish = function finish(kind, label, alpha, layer) {
    return addObject({
      positions: this.positions,
      uvs: this.uvs,
      colors: this.colors,
      indices: this.indices,
      kind,
      name: label,
      alpha: alpha == null ? 1 : alpha,
      layer: layer || "",
      texture: this.textured ? plywoodTex : blank,
      useTex: this.textured ? 1 : 0,
      meta: { kind, name: label, parts: this.parts },
    });
  };

  function addPad(center, size, color, label) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const curb = shade(color, -0.08);
    mesh.box(center, size, color, "slab");
    mesh.box([cx, cy + sy * 0.2, cz - sz * 0.5], [sx, sy * 0.45, 0.05], curb, "curb");
    mesh.box([cx, cy + sy * 0.2, cz + sz * 0.5], [sx, sy * 0.45, 0.05], curb, "curb");
    mesh.box([cx - sx * 0.5, cy + sy * 0.2, cz], [0.05, sy * 0.45, sz], curb, "curb");
    mesh.box([cx + sx * 0.5, cy + sy * 0.2, cz], [0.05, sy * 0.45, sz], curb, "curb");
    mesh.finish("footing", label);
  }

  function addFloor(center, size, color, label) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const countX = sx > 1.5 ? 3 : 2;
    const countZ = sz > 2 ? 3 : 2;
    const gap = 0.012;
    const cellX = sx / countX;
    const cellZ = sz / countZ;
    for (let iz = 0; iz < countZ; iz += 1) {
      for (let ix = 0; ix < countX; ix += 1) {
        const jitter = ((ix * 3 + iz * 7) % 5) * 0.02 - 0.04;
        mesh.box(
          [cx - sx / 2 + cellX * (ix + 0.5), cy, cz - sz / 2 + cellZ * (iz + 0.5)],
          [cellX - gap, sy, cellZ - gap],
          shade([1, 0.98, 0.94], jitter),
          "plywood sheet",
          "plywood",
        );
      }
    }
    mesh.finish("floor", label);
  }

  function addWall(center, size, color, label) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const alongX = sx >= sz;
    const span = alongX ? sx : sz;
    const thick = alongX ? sz : sx;
    const skinT = Math.min(0.012, thick * 0.22);
    const boardH = Math.min(0.1, sy * 0.12);
    const capH = Math.min(0.05, sy * 0.08);
    const skinH = sy - boardH - capH;
    const skinY = cy - sy / 2 + boardH + skinH / 2;
    const count = Math.max(1, Math.ceil(span / 1.22 - 1e-9));
    const cell = span / count;
    const gap = count > 1 ? 0.008 : 0;
    [-1, 1].forEach((face) => {
      const faceOff = face * (thick * 0.5 - skinT * 0.5);
      for (let index = 0; index < count; index += 1) {
        const along = -span / 2 + cell * (index + 0.5);
        const length = cell - gap;
        if (alongX) {
          mesh.box([cx + along, skinY, cz + faceOff], [length, skinH, skinT], [1, 1, 1], "plywood skin", "plywood");
          mesh.box([cx + along, cy - sy / 2 + boardH / 2, cz + faceOff], [length, boardH, skinT], [0.86, 0.82, 0.76], "baseboard", "plywood");
          mesh.box([cx + along, cy + sy / 2 - capH / 2, cz + faceOff], [length, capH, skinT], [1, 1, 1], "cap", "plywood");
        } else {
          mesh.box([cx + faceOff, skinY, cz + along], [skinT, skinH, length], [1, 1, 1], "plywood skin", "plywood");
          mesh.box([cx + faceOff, cy - sy / 2 + boardH / 2, cz + along], [skinT, boardH, length], [0.86, 0.82, 0.76], "baseboard", "plywood");
          mesh.box([cx + faceOff, cy + sy / 2 - capH / 2, cz + along], [skinT, capH, length], [1, 1, 1], "cap", "plywood");
        }
      }
    });
    const studW = 0.038;
    const studD = 0.018;
    const studN = Math.max(2, Math.floor(span / 0.406) + 1);
    const studColor = [0.55, 0.4, 0.26];
    for (let index = 0; index < studN; index += 1) {
      const along = -span / 2 + studW / 2 + ((span - studW) * index) / (studN - 1);
      if (alongX) mesh.box([cx + along, cy, cz - 0.014], [studW, sy * 0.9, studD], studColor, "stud");
      else mesh.box([cx - 0.014, cy, cz + along], [studD, sy * 0.9, studW], studColor, "stud");
    }
    mesh.finish("wall", label);
  }

  function addKitchen(center, size) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const bottom = cy - sy / 2;
    mesh.box([cx, bottom + 0.08, cz + 0.02], [sx * 0.96, 0.1, sz * 0.7], [0.25, 0.25, 0.27], "toe kick");
    const cabW = sx / 3;
    const cabH = sy * 0.62;
    const cabY = bottom + 0.1 + cabH / 2;
    for (let index = 0; index < 3; index += 1) {
      const x = cx - sx / 2 + cabW * (index + 0.5);
      const body = index === 1 ? [0.38, 0.32, 0.26] : [0.42, 0.36, 0.3];
      mesh.box([x, cabY, cz], [cabW * 0.92, cabH, sz * 0.82], body, "cabinet");
      mesh.box([x, cabY, cz - sz * 0.42], [cabW * 0.72, cabH * 0.72, 0.02], [0.5, 0.42, 0.32], "door");
    }
    const topH = 0.04;
    const topY = bottom + sy - topH / 2;
    mesh.box([cx, topY, cz - 0.02], [sx * 1.02, topH, sz * 1.08], [0.72, 0.73, 0.74], "countertop");
    mesh.box([cx + sx * 0.18, topY - 0.03, cz], [sx * 0.28, 0.06, sz * 0.45], [0.55, 0.62, 0.66], "sink");
    mesh.box([cx + sx * 0.18, topY + 0.06, cz + sz * 0.12], [0.03, 0.12, 0.03], [0.7, 0.72, 0.74], "faucet");
    mesh.box([cx, topY + 0.1, cz + sz * 0.48], [sx * 0.96, 0.16, 0.03], [0.78, 0.8, 0.82], "backsplash");
    return mesh.finish("fixture", "kitchen counter");
  }

  function addRug(center, size) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    mesh.box(center, size, [0.38, 0.18, 0.16], "border");
    mesh.box([cx, cy + sy * 0.4, cz], [sx * 0.82, sy, sz * 0.82], [0.55, 0.32, 0.3], "field");
    return mesh.finish("fixture", "living rug");
  }

  const doors = [];
  const pickables = [];
  const outlets = [];
  const cords = [];
  const lights = {};

  function fillSwing(builder, spec) {
    const metal = [0.68, 0.7, 0.73];
    const dark = [0.42, 0.44, 0.47];
    const wallT = 0.08;
    const jambW = 0.04;
    const floor = 0.11;
    const head = 2.16;
    const doorH = head - floor;
    const doorY = (floor + head) * 0.5;
    const hinge = spec.hingeX;
    const strike = spec.hingeX + 0.9;
    const z = spec.hingeZ;
    builder.box([hinge + jambW * 0.5, doorY, z], [jambW, doorH, wallT], dark, "jamb");
    builder.box([strike - jambW * 0.5, doorY, z], [jambW, doorH, wallT], dark, "jamb");
    builder.box([(hinge + strike) * 0.5, (head + 2.4) * 0.5, z], [0.9, 2.4 - head, wallT], dark, "header");
    const pivot = hinge + jambW;
    const leafW = strike - hinge - jambW * 2 - 0.008;
    const leafT = 0.08;
    const angle = -spec.open * (Math.PI / 2);
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    const along = leafW * 0.5;
    const swung = (extra, thick, y, sizeAlong, sizeY, sizeThick, color, role) => {
      builder.box(
        [pivot + (along + extra) * c - thick * s, y, z + (along + extra) * s + thick * c],
        [sizeAlong * Math.abs(c) + sizeThick * Math.abs(s), sizeY, sizeAlong * Math.abs(s) + sizeThick * Math.abs(c)],
        color,
        role,
      );
    };
    swung(0, 0, doorY, leafW, doorH - 0.02, leafT, metal, "leaf");
    swung(0, 0.02, doorY + 0.28, leafW * 0.72, 0.55, 0.012, dark, "panel");
    swung(0, 0.02, doorY - 0.42, leafW * 0.72, 0.55, 0.012, dark, "panel");
    swung(leafW * 0.36, 0.045, doorY, 0.04, 0.16, 0.04, [0.3, 0.31, 0.33], "handle");
  }

  function fillSlide(builder, spec) {
    const metal = [0.62, 0.64, 0.67];
    const floor = 0.11;
    const head = 2.16;
    const doorH = head - floor - 0.04;
    const doorY = floor + 0.02 + doorH * 0.5;
    const z = spec.closedZ + (spec.openZ - spec.closedZ) * spec.open;
    builder.box([spec.x, doorY, z], [0.05, doorH, spec.panelW], [1, 1, 1], "panel", "plywood");
    builder.box([spec.x, floor + 0.015, spec.trackZ], [0.04, 0.03, spec.trackLen], metal, "track");
    builder.box([spec.x, head - 0.015, spec.trackZ], [0.04, 0.03, spec.trackLen], metal, "track");
    builder.box([spec.pullX, doorY, z], [0.012, 0.14, 0.03], metal, "pull");
  }

  function addDoor(spec) {
    spec.open = 0;
    spec.target = 0;
    const builder = new MeshBuilder();
    spec.fill(builder, spec);
    const mesh = builder.finish("fixture", spec.label);
    mesh.dynamic = true;
    spec.mesh = mesh;
    doors.push(spec);
    return mesh;
  }

  function refreshDoor(spec) {
    const builder = new MeshBuilder();
    spec.fill(builder, spec);
    const next = new Float32Array(builder.positions);
    if (!spec.mesh || next.length !== spec.mesh.positions.length) return;
    const uvs = new Float32Array(builder.uvs);
    spec.mesh.positions = next;
    spec.mesh.uvs = uvs;
    gl.bindBuffer(gl.ARRAY_BUFFER, spec.mesh.posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, next, gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, spec.mesh.uvBuf);
    gl.bufferData(gl.ARRAY_BUFFER, uvs, gl.DYNAMIC_DRAW);
    measureMesh(spec.mesh);
  }

  function updateDoors(dt) {
    doors.forEach((spec) => {
      const gap = spec.target - spec.open;
      if (Math.abs(gap) < 0.001) return;
      const step = Math.min(Math.abs(gap), dt * 1.8);
      spec.open += Math.sign(gap) * step;
      refreshDoor(spec);
    });
  }

  function nearestDoor() {
    let best = null;
    let bestDistance = 2.1;
    doors.forEach((spec) => {
      const distance = Math.hypot(eye.x - spec.useX, eye.z - spec.useZ);
      if (distance < bestDistance) {
        best = spec;
        bestDistance = distance;
      }
    });
    return best;
  }

  function toggleDoor() {
    if (mode !== "walk") return;
    if (activeScene && !activeScene.house) {
      showDetail("Doors are on the house render. Choose House on the right.");
      return;
    }
    const spec = nearestDoor();
    if (!spec) {
      status.textContent = "Move closer to a door, then press F or right click.";
      return;
    }
    spec.target = spec.target > 0.5 ? 0 : 1;
    status.textContent = spec.target ? `${spec.label} is opening.` : `${spec.label} is closing.`;
  }

  function addMetalDoor(hingeX, openingZ) {
    addDoor({
      label: "front metal door",
      hingeX,
      hingeZ: openingZ,
      useX: hingeX + 0.45,
      useZ: openingZ,
      fill: fillSwing,
    });
  }

  function addSlider(x, pullX, closedZ, openZ, panelW, label) {
    addDoor({
      label,
      x,
      pullX,
      closedZ,
      openZ,
      trackZ: (closedZ + openZ) * 0.5,
      panelW,
      trackLen: Math.abs(closedZ - openZ) + panelW,
      useX: x,
      useZ: closedZ,
      fill: fillSlide,
    });
  }

  function addDesk(center, size) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const bottom = cy - sy / 2;
    const wood = [0.4, 0.28, 0.18];
    const topH = 0.04;
    const topY = bottom + sy * 0.78;
    const leg = 0.05;
    const legH = topY - topH / 2 - bottom;
    mesh.box([cx, topY, cz], [sx, topH, sz], shade(wood, 0.06), "top");
    [-1, 1].forEach((dx) => {
      [-1, 1].forEach((dz) => {
        mesh.box(
          [cx + dx * (sx / 2 - leg), bottom + legH / 2, cz + dz * (sz / 2 - leg)],
          [leg, legH, leg],
          shade(wood, -0.08),
          "leg",
        );
      });
    });
    mesh.box([cx, bottom + legH * 0.45, cz - sz * 0.28], [sx * 0.85, legH * 0.7, sz * 0.28], shade(wood, -0.04), "drawer");
    mesh.box([cx, topY + 0.14, cz + sz * 0.05], [0.03, 0.22, 0.32], [0.15, 0.17, 0.2], "monitor");
    mesh.box([cx, topY + 0.02, cz + sz * 0.05], [0.08, 0.02, 0.1], [0.2, 0.2, 0.22], "stand");
    return mesh.finish("fixture", "office desk");
  }

  function addBed(center, size) {
    const mesh = new MeshBuilder();
    const [cx, cy, cz] = center;
    const [sx, sy, sz] = size;
    const bottom = cy - sy / 2;
    const frame = [0.36, 0.26, 0.2];
    const sheet = [0.58, 0.66, 0.76];
    [-1, 1].forEach((dx) => {
      [-1, 1].forEach((dz) => {
        mesh.box(
          [cx + dx * (sx / 2 - 0.04), bottom + 0.05, cz + dz * (sz / 2 - 0.05)],
          [0.05, 0.1, 0.05],
          frame,
          "leg",
        );
      });
    });
    mesh.box([cx, bottom + 0.12, cz], [sx * 0.96, 0.08, sz * 0.96], frame, "frame");
    mesh.box([cx, bottom + 0.22, cz], [sx * 0.9, 0.12, sz * 0.88], shade(sheet, 0.05), "mattress");
    mesh.box([cx, bottom + 0.29, cz - sz * 0.12], [sx * 0.88, 0.06, sz * 0.5], shade(sheet, -0.08), "blanket");
    mesh.box([cx - sx * 0.18, bottom + 0.32, cz + sz * 0.32], [sx * 0.32, 0.08, sz * 0.16], [0.85, 0.86, 0.88], "pillow");
    mesh.box([cx + sx * 0.18, bottom + 0.32, cz + sz * 0.32], [sx * 0.32, 0.08, sz * 0.16], [0.78, 0.8, 0.84], "pillow");
    mesh.box([cx, bottom + 0.32, cz + sz * 0.46], [sx * 0.96, 0.36, 0.05], shade(frame, -0.05), "headboard");
    return mesh.finish("fixture", "bedroom bed");
  }

  function addShower(center, size) {
    const mesh = new MeshBuilder();
    const glass = new MeshBuilder();
    const [cx, , cz] = center;
    const [sx, sy, sz] = size;
    const pan = [0.45, 0.47, 0.5];
    const metal = [0.7, 0.72, 0.75];
    mesh.box([cx, 0.14, cz], [sx, 0.06, sz], pan, "pan");
    mesh.box([cx, 0.175, cz], [0.08, 0.02, 0.08], [0.25, 0.27, 0.3], "drain");
    mesh.box([cx, 0.21, cz - sz * 0.5], [sx, 0.08, 0.04], pan, "curb");
    mesh.box([cx, 0.21, cz + sz * 0.5], [sx, 0.08, 0.04], pan, "curb");
    mesh.box([cx - sx * 0.5, 0.21, cz], [0.04, 0.08, sz], pan, "curb");
    mesh.box([cx + sx * 0.5, 0.21, cz], [0.04, 0.08, sz], pan, "curb");
    mesh.box([cx + sx * 0.28, 1.85, cz], [0.08, 0.05, 0.08], metal, "head");
    mesh.box([cx + sx * 0.38, 1.55, cz], [0.04, 0.28, 0.04], metal, "arm");
    mesh.box([cx - sx * 0.5, 1.15, cz - sz * 0.42], [0.04, 1.9, 0.04], metal, "post");
    mesh.box([cx - sx * 0.5, 1.15, cz + sz * 0.42], [0.04, 1.9, 0.04], metal, "post");
    mesh.box([cx - sx * 0.42, 1.15, cz + sz * 0.5], [0.04, 1.9, 0.04], metal, "post");
    mesh.box([cx + sx * 0.42, 1.15, cz + sz * 0.5], [0.04, 1.9, 0.04], metal, "post");
    const solid = mesh.finish("fixture", "bathroom shower");
    glass.box([cx - sx * 0.5, 1.15, cz], [0.015, 1.75, sz * 0.72], [0.75, 0.84, 0.88], "glass");
    glass.box([cx, 1.15, cz + sz * 0.5], [sx * 0.72, 1.75, 0.015], [0.75, 0.84, 0.88], "glass");
    const pane = glass.finish("fixture", "bathroom shower glass", 0.35);
    solid.group = [solid, pane];
    pane.group = solid.group;
    return solid;
  }

  function segment(builder, a, b, thick, color, role) {
    builder.box(
      [(a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5],
      [Math.max(thick, Math.abs(a[0] - b[0])), Math.max(thick, Math.abs(a[1] - b[1])), Math.max(thick, Math.abs(a[2] - b[2]))],
      color,
      role || "run",
    );
  }

  function addTubes(layer, name, routes, thick, color) {
    const mesh = new MeshBuilder();
    routes.forEach((points) => {
      for (let index = 0; index < points.length - 1; index += 1) segment(mesh, points[index], points[index + 1], thick, color, name);
    });
    return mesh.finish("fixture", name, 1, layer);
  }

  function paintColor(mesh, color) {
    const colors = mesh.colors;
    for (let index = 0; index < colors.length; index += 3) {
      colors[index] = color[0];
      colors[index + 1] = color[1];
      colors[index + 2] = color[2];
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.colorBuf);
    gl.bufferData(gl.ARRAY_BUFFER, colors, gl.DYNAMIC_DRAW);
  }

  function registerBox(center, size, spec) {
    const item = {
      min: center.map((value, index) => value - Math.max(size[index], 0.08) / 2),
      max: center.map((value, index) => value + Math.max(size[index], 0.08) / 2),
      layer: spec.layer || "",
      detail: spec.detail,
      action: spec.action || null,
      sceneId: activeScene ? activeScene.id : 1,
    };
    if (spec.mesh) {
      if (!spec.mesh.picks) spec.mesh.picks = [];
      spec.mesh.picks.push(item);
      if (spec.movable) {
        spec.mesh.item = true;
        spec.mesh.seat = spec.seat || "floor";
      }
    }
    pickables.push(item);
    return item;
  }

  function addPlate(spec) {
    const mesh = new MeshBuilder();
    mesh.box(spec.center, spec.size, spec.color, "plate");
    const along = Math.abs(spec.normal[0]) > 0.5 ? 0 : 2;
    const face = spec.center.map((value, index) => value + spec.normal[index] * spec.size[along] * 0.5);
    const tangent = along === 0 ? 2 : 0;
    [-1, 1].forEach((side) => {
      const at = face.slice();
      at[tangent] += side * 0.012;
      const slot = [0.008, 0.02, 0.008];
      slot[along] = 0.004;
      mesh.box(at, slot, [0.12, 0.12, 0.13], "slot");
    });
    mesh.finish("fixture", spec.label, 1, spec.layer);
    spec.face = face;
    if (!spec.cords) spec.cords = [];
    if (spec.kind === "outlet") outlets.push(spec);
    registerBox(spec.center, spec.size, {
      layer: spec.layer,
      detail: () => spec.detail(),
      action: spec.action,
    });
  }

  function addOutlet(id, center, normal, label, about) {
    const spec = {
      id,
      center,
      normal,
      size: Math.abs(normal[0]) > 0.5 ? [0.012, 0.08, 0.08] : [0.08, 0.08, 0.012],
      color: [0.84, 0.83, 0.78],
      label,
      layer: "electrical",
      kind: "outlet",
      about,
      cords: [],
      slots: 0,
    };
    spec.detail = () => {
      const plugged = spec.cords.filter((cord) => cord.plugged).map((cord) => cord.name);
      const pulled = spec.cords.filter((cord) => !cord.plugged).map((cord) => cord.name);
      const used = plugged.length ? `${plugged.join(" and ")} ${plugged.length > 1 ? "are" : "is"} plugged in.` : "Nothing is plugged in.";
      const out = pulled.length ? ` ${pulled.join(" and ")} ${pulled.length > 1 ? "are" : "is"} pulled out and still aimed at the slots.` : "";
      return `${about} ${used}${out}`;
    };
    spec.action = () => spec.cords.forEach(toggleCord);
    addPlate(spec);
  }

  function addSwitch(center, normal, label, lightId, sentence) {
    const spec = {
      center,
      normal,
      size: Math.abs(normal[0]) > 0.5 ? [0.012, 0.08, 0.07] : [0.07, 0.08, 0.012],
      color: [0.86, 0.84, 0.78],
      label,
      layer: "electrical",
    };
    spec.detail = () => `${sentence} ${lights[lightId].on ? "The light is on." : "The light is off."}`;
    spec.action = () => setLight(lights[lightId], !lights[lightId].on);
    addPlate(spec);
  }

  function addLight(id, center, label, sentence) {
    const mesh = new MeshBuilder();
    mesh.box(center, [0.16, 0.035, 0.16], [1, 0.93, 0.75], "lamp");
    const built = mesh.finish("fixture", label, 1, "electrical");
    lights[id] = { on: true, mesh: built };
    registerBox(center, [0.2, 0.08, 0.2], {
      layer: "electrical",
      detail: () => `${sentence} ${lights[id].on ? "The lamp is on." : "The lamp is off."}`,
    });
  }

  function setLight(light, on) {
    light.on = on;
    paintColor(light.mesh, on ? [1, 0.93, 0.75] : [0.2, 0.18, 0.14]);
  }

  function addValve(center, layer, label, sentence) {
    const mesh = new MeshBuilder();
    mesh.box(center, [0.06, 0.06, 0.06], [0.2, 0.55, 0.28], "valve");
    const built = mesh.finish("fixture", label, 1, layer);
    const valve = { open: true, mesh: built };
    registerBox(center, [0.1, 0.1, 0.1], {
      layer,
      detail: () => `${sentence} The shutoff is ${valve.open ? "open" : "shut"}.`,
      action: () => {
        valve.open = !valve.open;
        paintColor(built, valve.open ? [0.2, 0.55, 0.28] : [0.62, 0.16, 0.14]);
      },
    });
  }

  function claim(outlet) {
    const slot = outlet.slots;
    outlet.slots += 1;
    const along = Math.abs(outlet.normal[0]) > 0.5 ? 0 : 2;
    const tangent = [0, 0, 0];
    tangent[along === 0 ? 2 : 0] = 1;
    const shift = slot * 0.028;
    return {
      seat: outlet.face.map((value, index) => value + outlet.normal[index] * 0.012 + tangent[index] * shift),
      loose: outlet.face.map((value, index) => value + outlet.normal[index] * 0.15 + tangent[index] * shift),
    };
  }

  function nearestFree(from) {
    const open = outlets.filter((item) => item.slots < 2);
    const pool = open.length ? open : outlets;
    let best = null;
    let score = Infinity;
    pool.forEach((item) => {
      const dist = Math.hypot(item.face[0] - from[0], item.face[2] - from[2]);
      if (dist < score) {
        score = dist;
        best = item;
      }
    });
    return best;
  }

  function fillCord(builder, spec) {
    const end = spec.plugged ? spec.seat : spec.loose;
    const from = spec.from;
    const y = 0.16;
    const points = spec.outside
      ? [from, [from[0], y, from[2]], [from[0], y, -1.85], [end[0], y, -1.85], [end[0], y, end[2]], end]
      : [from, [from[0], y, from[2]], [end[0], y, from[2]], [end[0], y, end[2]], end];
    for (let index = 0; index < points.length - 1; index += 1) segment(builder, points[index], points[index + 1], 0.008, [0.1, 0.1, 0.11], "cord");
    const along = Math.abs(spec.normal[0]) > 0.5 ? 0 : 2;
    const body = [0.024, 0.02, 0.024];
    body[along] = 0.018;
    builder.box(end, body, [0.14, 0.14, 0.15], "plug");
    const tangent = [0, 0, 0];
    tangent[along === 0 ? 2 : 0] = 1;
    [-1, 1].forEach((side) => {
      const prong = end.map((value, index) => value - spec.normal[index] * 0.014 + tangent[index] * side * 0.006);
      const prongSize = [0.004, 0.004, 0.004];
      prongSize[along] = 0.012;
      builder.box(prong, prongSize, [0.7, 0.71, 0.72], "prong");
    });
  }

  function refreshCord(spec) {
    const builder = new MeshBuilder();
    fillCord(builder, spec);
    const next = new Float32Array(builder.positions);
    if (!spec.mesh || next.length !== spec.mesh.positions.length) return;
    spec.mesh.positions = next;
    spec.mesh.uvs = new Float32Array(builder.uvs);
    gl.bindBuffer(gl.ARRAY_BUFFER, spec.mesh.posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, next, gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, spec.mesh.uvBuf);
    gl.bufferData(gl.ARRAY_BUFFER, spec.mesh.uvs, gl.DYNAMIC_DRAW);
    const end = spec.plugged ? spec.seat : spec.loose;
    if (spec.pick) {
      spec.pick.min = end.map((value) => value - 0.05);
      spec.pick.max = end.map((value) => value + 0.05);
    }
    measureMesh(spec.mesh);
  }

  function toggleCord(spec) {
    spec.plugged = !spec.plugged;
    refreshCord(spec);
  }

  function attachCord(from, name, outletId) {
    const outlet = outletId ? outlets.find((item) => item.id === outletId) : nearestFree(from);
    if (!outlet) return null;
    const seat = claim(outlet);
    const spec = {
      from,
      name,
      normal: outlet.normal.slice(),
      seat: seat.seat,
      loose: seat.loose,
      plugged: true,
      outside: Math.abs(from[0]) > 1.7 || Math.abs(from[2]) > 1.7,
    };
    const builder = new MeshBuilder();
    fillCord(builder, spec);
    spec.mesh = builder.finish("fixture", `${name} cord`, 1, "cords");
    const tell = () => (spec.plugged
      ? `${name} cord is plugged into the ${outlet.label}. The prongs sit in the slots.`
      : `${name} cord is pulled out of the ${outlet.label}. The plug still points at the slots.`);
    spec.pick = registerBox(spec.seat, [0.08, 0.08, 0.08], {
      layer: "cords",
      detail: tell,
      action: () => toggleCord(spec),
    });
    registerBox(from, [0.1, 0.1, 0.1], {
      layer: "cords",
      detail: tell,
      action: () => toggleCord(spec),
    });
    outlet.cords.push(spec);
    cords.push(spec);
    return spec;
  }

  function placeServices() {
    const westCable = -HALF + 0.006;
    const westPipe = -HALF + 0.018;
    const eastCable = HALF + 0.006;
    const eastPipe = HALF + 0.018;
    const northCable = HALF + 0.006;
    const northPipe = HALF + 0.018;
    const southCable = -HALF + 0.006;
    const yCable = 2.3;
    const panel = new MeshBuilder();
    panel.box([-1.478, 1.45, -1.05], [0.012, 0.42, 0.28], [0.78, 0.8, 0.76], "door");
    panel.box([-1.492, 1.45, -1.05], [0.016, 0.34, 0.2], [0.22, 0.23, 0.25], "breakers");
    panel.finish("fixture", "electrical panel", 1, "electrical");
    registerBox([-1.478, 1.45, -1.05], [0.08, 0.46, 0.32], {
      layer: "electrical",
      detail: () => "Main panel on the west wall. Yellow cable leaves the top, stays in the stud cavity, and drops to each outlet, switch, and light.",
    });
    addTubes("electrical", "electrical wiring", [
      [[westCable, 1.45, -1.05], [westCable, yCable, -1.05], [westCable, yCable, northCable], [eastCable, yCable, northCable], [eastCable, yCable, southCable]],
      [[westCable, yCable, 0.72], [westCable, 0.38, 0.72], [-1.472, 0.38, 0.72]],
      [[-0.55, yCable, northCable], [-0.55, 1.18, northCable], [-0.55, 1.18, 1.472]],
      [[eastCable, yCable, 1.3], [eastCable, 0.38, 1.3], [1.472, 0.38, 1.3]],
      [[eastCable, yCable, -0.32], [eastCable, 1.08, -0.32], [1.472, 1.08, -0.32]],
      [[0.4, yCable, southCable], [0.4, 0.38, southCable], [0.4, 0.38, -1.472]],
      [[0.12, yCable, southCable], [0.12, 1.15, southCable], [0.12, 1.15, -1.472]],
      [[0.259, yCable, northCable], [0.259, yCable, 0.4], [0.259, 1.15, 0.4]],
      [[0.351, yCable, -0.22], [0.351, 1.15, -0.22]],
      [[westCable, yCable, 0.2], [-0.55, yCable, 0.2]],
      [[eastCable, yCable, 0.7], [1.05, yCable, 0.7]],
      [[eastCable, yCable, -0.7], [0.7, yCable, -0.7]],
    ], 0.008, [0.86, 0.72, 0.28]);
    addOutlet("office", [-1.478, 0.38, 0.72], [1, 0, 0], "office outlet", "Office outlet on the west wall, on the general circuit.");
    addOutlet("kitchen", [-0.55, 1.18, 1.478], [0, 0, -1], "kitchen outlet", "Kitchen outlet above the counter. The range igniter cord uses this plate.");
    addOutlet("living", [0.4, 0.38, -1.478], [0, 0, 1], "living outlet", "Living outlet on the front wall, to the right of the metal door.");
    addOutlet("bedroom", [1.478, 0.38, 1.3], [-1, 0, 0], "bedroom outlet", "Bedroom outlet on the east wall, past the head of the bed.");
    addOutlet("bath", [1.478, 1.08, -0.32], [-1, 0, 0], "bathroom outlet", "Bathroom outlet above the sink and clear of the shower. It is the wet-area outlet.");
    addLight("main", [-0.55, 2.28, 0.2], "main light", "Main room light, fed from the west panel.");
    addLight("bed", [1.05, 2.28, 0.7], "bedroom light", "Bedroom light, fed from the west panel.");
    addLight("bath", [0.7, 2.28, -0.7], "bathroom light", "Bathroom light, clear of the shower head.");
    addSwitch([0.12, 1.15, -1.478], [0, 0, 1], "entry switch", "main", "Entry switch by the front door. It feeds the main light.");
    addSwitch([0.259, 1.15, 0.4], [-1, 0, 0], "bedroom switch", "bed", "Bedroom switch beside the slider. It feeds the bedroom light.");
    addSwitch([0.351, 1.15, -0.22], [1, 0, 0], "bathroom switch", "bath", "Bathroom switch inside the room, clear of the slider. It feeds the bathroom light.");
    addTubes("plumbing", "cold water", [
      [[-1.7, 0.32, -1.28], [westPipe, 0.32, -1.28], [westPipe, 0.24, -1.28], [-1.3, 0.24, -1.28]],
      [[westPipe, 0.24, -1.28], [westPipe, 0.24, northPipe], [eastPipe, 0.24, northPipe]],
      [[-0.63, 0.24, northPipe], [-0.63, 1.0, northPipe], [-0.63, 1.0, 1.2]],
      [[eastPipe, 0.24, northPipe], [eastPipe, 0.24, -1.2]],
      [[eastPipe, 0.24, -0.95], [eastPipe, 1.15, -0.95], [1.3, 1.15, -0.95]],
      [[eastPipe, 0.24, -0.32], [1.2, 0.24, -0.32], [1.2, 0.68, -0.32]],
      [[eastPipe, 0.24, -0.14], [0.62, 0.24, -0.14], [0.62, 0.42, -0.14]],
    ], 0.012, [0.22, 0.46, 0.82]);
    addTubes("plumbing", "hot water", [
      [[-1.3, 0.72, -1.28], [westPipe, 0.72, -1.28], [westPipe, 0.4, -1.28], [westPipe, 0.4, northPipe], [eastPipe, 0.4, northPipe], [eastPipe, 0.4, -0.9]],
      [[-0.63, 0.4, northPipe], [-0.63, 1.0, northPipe], [-0.63, 1.0, 1.18]],
      [[eastPipe, 0.4, -0.9], [eastPipe, 1.15, -0.9], [1.24, 1.15, -0.9]],
      [[eastPipe, 0.4, -0.32], [1.2, 0.4, -0.32], [1.2, 0.68, -0.28]],
    ], 0.012, [0.78, 0.24, 0.18]);
    addTubes("plumbing", "drain line", [
      [[-0.63, 0.85, 1.18], [-0.63, 0.1, 1.18], [westPipe, 0.1, 1.18], [westPipe, 0.1, -1.28], [westPipe, -0.02, -1.28]],
      [[1.15, 0.12, -0.95], [eastPipe, 0.12, -0.95], [eastPipe, 0.1, -0.95], [eastPipe, 0.1, -1.2]],
      [[0.62, 0.12, -0.32], [0.62, 0.1, -0.32], [eastPipe, 0.1, -0.32]],
      [[1.2, 0.5, -0.32], [1.2, 0.1, -0.32], [eastPipe, 0.1, -0.32]],
    ], 0.016, [0.42, 0.44, 0.46]);
    addTubes("gas", "gas line", [
      [[-1.65, 0.45, -1.15], [westPipe, 0.45, -1.15], [westPipe, 0.56, -1.15], [westPipe, 0.56, -1.28], [-1.42, 0.56, -1.28]],
      [[westPipe, 0.56, -1.15], [westPipe, 0.56, northPipe], [0.0, 0.56, northPipe], [0.0, 0.56, 1.39], [0.0, 0.72, 1.39]],
    ], 0.014, [0.93, 0.78, 0.18]);
    const meter = new MeshBuilder();
    meter.box([-1.65, 0.48, -1.15], [0.16, 0.28, 0.18], [0.7, 0.72, 0.68], "body");
    meter.box([-1.65, 0.5, -1.05], [0.1, 0.1, 0.02], [0.86, 0.87, 0.82], "dial");
    meter.finish("fixture", "gas meter", 1, "gas");
    registerBox([-1.65, 0.48, -1.15], [0.22, 0.34, 0.24], {
      layer: "gas",
      detail: () => "Gas meter outside the west wall. The yellow line feeds the water heater and the range. Each run has its own shutoff.",
    });
    const heater = new MeshBuilder();
    heater.box([-1.3, 0.42, -1.28], [0.26, 0.62, 0.26], [0.72, 0.74, 0.76], "tank");
    heater.box([-1.3, 0.84, -1.28], [0.06, 0.24, 0.06], [0.5, 0.52, 0.54], "flue");
    const heaterMesh = heater.finish("fixture", "water heater", 1, "plumbing");
    registerBox([-1.3, 0.47, -1.28], [0.32, 0.8, 0.32], {
      mesh: heaterMesh,
      movable: true,
      layer: "plumbing",
      detail: () => "Water heater in the front corner. Cold enters from the main, hot leaves the top, gas feeds the burner, and the flue goes up.",
    });
    const toilet = new MeshBuilder();
    toilet.box([0.62, 0.25, -0.32], [0.34, 0.28, 0.42], [0.9, 0.91, 0.9], "bowl");
    toilet.box([0.62, 0.41, -0.14], [0.28, 0.28, 0.12], [0.9, 0.91, 0.9], "tank");
    toilet.box([0.62, 0.4, -0.32], [0.32, 0.04, 0.36], [0.82, 0.84, 0.84], "seat");
    const toiletMesh = toilet.finish("fixture", "bathroom toilet", 1);
    registerBox([0.62, 0.33, -0.28], [0.4, 0.5, 0.55], {
      mesh: toiletMesh,
      movable: true,
      detail: () => "Toilet. A cold line fills the tank, and the drain leaves the bowl toward the east wall.",
    });
    const sink = new MeshBuilder();
    sink.box([1.2, 0.35, -0.32], [0.36, 0.48, 0.3], [0.45, 0.38, 0.3], "cabinet");
    sink.box([1.2, 0.61, -0.32], [0.34, 0.06, 0.26], [0.86, 0.87, 0.86], "basin");
    sink.box([1.2, 0.71, -0.28], [0.03, 0.12, 0.03], [0.7, 0.72, 0.74], "faucet");
    const sinkMesh = sink.finish("fixture", "bathroom sink", 1);
    registerBox([1.2, 0.44, -0.32], [0.42, 0.7, 0.36], {
      mesh: sinkMesh,
      movable: true,
      detail: () => "Bathroom sink. Hot and cold rise into the faucet, and the drain drops through the cabinet.",
    });
    const range = new MeshBuilder();
    range.box([-0.04, 0.46, 1.16], [0.4, 0.7, 0.42], [0.25, 0.26, 0.28], "body");
    range.box([-0.04, 0.38, 0.96], [0.32, 0.4, 0.02], [0.16, 0.16, 0.17], "door");
    range.box([-0.04, 0.82, 1.16], [0.34, 0.02, 0.3], [0.18, 0.18, 0.2], "grate");
    range.box([-0.12, 0.84, 1.16], [0.08, 0.02, 0.08], [0.4, 0.1, 0.08], "burner");
    range.box([0.04, 0.84, 1.16], [0.08, 0.02, 0.08], [0.4, 0.1, 0.08], "burner");
    const rangeMesh = range.finish("fixture", "gas range", 1);
    registerBox([-0.04, 0.48, 1.16], [0.46, 0.8, 0.48], {
      mesh: rangeMesh,
      movable: true,
      detail: () => "Gas range. The yellow gas line enters the back, and the igniter cord plugs into the kitchen outlet.",
    });
    addValve([-1.7, 0.32, -1.28], "plumbing", "main water shutoff", "Main water shutoff where the cold line enters the west wall.");
    addValve([-1.42, 0.56, -1.28], "gas", "heater gas shutoff", "Gas shutoff at the water heater.");
    addValve([0.0, 0.56, 1.42], "gas", "range gas shutoff", "Gas shutoff just behind the range, on the yellow line.");
    attachCord([-1.02, 0.6, 0.86], "Desk", "office");
    attachCord([0.22, 0.5, 1.18], "Range", "kitchen");
  }

  function showDetail(text) {
    const detail = document.getElementById("detail");
    if (detail) detail.textContent = text;
    status.textContent = text;
  }

  function rayAabb(origin, dir, min, max) {
    let near = 0;
    let far = 80;
    for (let axis = 0; axis < 3; axis += 1) {
      if (Math.abs(dir[axis]) < 1e-8) {
        if (origin[axis] < min[axis] || origin[axis] > max[axis]) return null;
        continue;
      }
      let start = (min[axis] - origin[axis]) / dir[axis];
      let end = (max[axis] - origin[axis]) / dir[axis];
      if (start > end) {
        const swap = start;
        start = end;
        end = swap;
      }
      near = Math.max(near, start);
      far = Math.min(far, end);
      if (near > far) return null;
    }
    return near;
  }

  function pick(origin, dir, limit) {
    let best = null;
    let bestT = limit;
    pickables.forEach((item) => {
      if (activeScene && item.sceneId !== activeScene.id) return;
      if (item.layer) {
        const toggle = document.getElementById(item.layer);
        if (toggle && !toggle.checked) return;
      }
      const hit = rayAabb(origin, dir, item.min, item.max);
      if (hit != null && hit < bestT) {
        bestT = hit;
        best = item;
      }
    });
    return best;
  }

  function activate(item) {
    if (!item) return;
    if (item.action) item.action();
    showDetail(item.detail());
  }

  function cameraRay(ndcX, ndcY) {
    let origin;
    let target;
    if (mode === "walk") {
      const look = lookVector();
      origin = { x: eye.x, y: eye.y, z: eye.z };
      target = { x: eye.x + look.x, y: eye.y + look.y, z: eye.z + look.z };
    } else {
      origin = orbitEye();
      target = orbitTarget;
    }
    let fx = target.x - origin.x;
    let fy = target.y - origin.y;
    let fz = target.z - origin.z;
    let len = Math.hypot(fx, fy, fz) || 1;
    fx /= len; fy /= len; fz /= len;
    let rx = -fz;
    let rz = fx;
    len = Math.hypot(rx, rz) || 1;
    rx /= len; rz /= len;
    const ux = -rz * fy;
    const uy = rz * fx - rx * fz;
    const uz = rx * fy;
    const aspect = canvas.clientWidth / Math.max(1, canvas.clientHeight);
    const tan = Math.tan((55 * Math.PI) / 360);
    const dx = ndcX * tan * aspect;
    const dy = ndcY * tan;
    return {
      origin: [origin.x, origin.y, origin.z],
      dir: [fx + rx * dx + ux * dy, fy + uy * dy, fz + rz * dx + uz * dy],
    };
  }

  function useLook() {
    const look = lookVector();
    const hit = pick([eye.x, eye.y, eye.z], [look.x, look.y, look.z], 3.2);
    if (!hit) {
      showDetail("Nothing close in front of you. Look at an outlet, switch, valve, or cord and press E.");
      return;
    }
    activate(hit);
  }

  function describeCut() {
    if (!cutOn) {
      showDetail("The walls are whole. Move the slider beside the model to cut into them.");
      return;
    }
    const walls = [
      ["north wall", 2, HALF, 0, HALF * 2, 0],
      ["front wall", 2, -HALF, 0, HALF * 2, 0],
      ["west wall", 0, -HALF, 2, HALF * 2, 0],
      ["east wall", 0, HALF, 2, HALF * 2, 0],
      ["room divider", 0, FOOT, 2, HALF * 2, 0],
      ["bedroom wall", 2, 0, 0, 1.14, 0.914],
    ];
    const names = [];
    let onGap = false;
    walls.forEach(([name, axis, at, spanAxis, span, origin]) => {
      const inside = cutAxis === axis && Math.abs(cutValue - at) <= 0.06;
      const start = origin - span / 2;
      const end = origin + span / 2;
      const across = cutAxis === spanAxis && cutValue >= start - 0.02 && cutValue <= end + 0.02;
      if (inside || across) names.push(name);
      if (!across) return;
      const count = Math.max(1, Math.ceil(span / 1.22 - 1e-9));
      const cell = span / count;
      for (let index = 1; index < count; index += 1) {
        const joint = origin - span / 2 + cell * index;
        if (Math.abs(cutValue - joint) < 0.03) onGap = true;
      }
    });
    const where = names.length ? `The cut crosses ${[...new Set(names)].join(", ")}.` : "The plane is in open space.";
    const gapText = onGap ? " It sits on an 8 mm gap between plywood sheets." : "";
    const axisName = cutAxis === 0 ? "X" : cutAxis === 1 ? "Y depth" : "Z";
    const side = cutFlip ? "The low side is hidden." : "The high side is hidden.";
    showDetail(`Cutaway ${Math.round(cutPercent)}% on ${axisName}. ${side} ${where}${gapText}`);
  }

  function frame(target, dist, pitch, yaw, text) {
    mode = "orbit";
    if (document.exitPointerLock) document.exitPointerLock();
    orbitTarget = { x: target[0], y: target[1], z: target[2] };
    orbitDist = dist;
    orbitPitch = pitch;
    orbitYaw = yaw;
    showDetail(text);
  }

  function sceneExtent() {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    objects.forEach((mesh) => {
      if (!mesh.bounds) return;
      for (let axis = 0; axis < 3; axis += 1) {
        if (mesh.bounds.min[axis] < min[axis]) min[axis] = mesh.bounds.min[axis];
        if (mesh.bounds.max[axis] > max[axis]) max[axis] = mesh.bounds.max[axis];
      }
    });
    if (min[0] === Infinity) return { min: [-1, -1, -1], max: [1, 1, 1] };
    return { min, max };
  }

  function applyCut() {
    const extent = sceneExtent();
    const span = Math.max(0.001, extent.max[cutAxis] - extent.min[cutAxis]);
    const pad = span * 0.01;
    cutValue = extent.min[cutAxis] - pad + (span + pad * 2) * (cutPercent / 100);
    cutEdge = Math.max(0.008, Math.min(0.035, span * 0.0035));
  }

  function setCutAxis(axis) {
    cutAxis = axis;
    ["cutx", "cuty", "cutz"].forEach((id, index) => {
      document.getElementById(id).className = index === axis ? "current" : "";
    });
    cutOn = true;
    document.getElementById("cuton").checked = true;
    applyCut();
    describeCut();
    frameDirty = true;
    batchDirty = true;
  }

  function placeHouse() {
    const foot = 0.3048;
    const half = 5 * foot;
    const wallT = 0.08;
    const wallH = 2.4;
    const wallY = wallH * 0.5;
    const partX = foot;
    const wall = [0.78, 0.63, 0.4];
    const floor = [0.73, 0.58, 0.38];
    addPad([0, 0.025, 0], [half * 2 + 0.16, 0.05, half * 2 + 0.16], [0.35, 0.36, 0.38], "pad");
    addFloor([(-half + partX) * 0.5, 0.08, 0], [partX + half - wallT, 0.06, half * 2 - wallT * 2], floor, "kitchen living office floor");
    addFloor([(partX + half) * 0.5, 0.08, half * 0.5], [half - partX - wallT, 0.06, half - wallT], floor, "bedroom floor");
    addFloor([(partX + half) * 0.5, 0.08, -half * 0.5], [half - partX - wallT, 0.06, half - wallT], floor, "bathroom floor");
    addWall([0, wallY, half], [half * 2, wallH, wallT], wall, "north wall");
    addWall([-1.282, wallY, -half], [0.484, wallH, wallT], wall, "front wall");
    addWall([0.692, wallY, -half], [1.664, wallH, wallT], wall, "front wall");
    addWall([-half, wallY, 0], [wallT, wallH, half * 2], wall, "west wall");
    addWall([half, wallY, 0], [wallT, wallH, half * 2], wall, "east wall");
    addWall([partX, wallY, 0], [wallT, wallH, 0.75], wall, "room divider");
    addWall([partX, wallY, 1.3245], [wallT, wallH, 0.399], wall, "bedroom jamb");
    addWall([partX, wallY, -1.3245], [wallT, wallH, 0.399], wall, "bathroom jamb");
    addWall([0.914, wallY, 0], [1.14, wallH, wallT], wall, "bedroom bathroom wall");
    addMetalDoor(-1.04, -half);
    addSlider(partX, partX - 0.05, 0.75, 0.725, 0.7, "bedroom slide door");
    addSlider(partX, partX + 0.05, -0.75, -0.725, 0.7, "bathroom slide door");
    const kitchenMesh = addKitchen([-0.85, 0.54, 1.12], [1.2, 0.86, 0.5]);
    const rugMesh = addRug([-0.4, 0.12, -0.15], [0.75, 0.02, 0.7]);
    const deskMesh = addDesk([-1.02, 0.48, 0.5], [0.48, 0.74, 0.8]);
    const bedMesh = addBed([1.02, 0.32, 0.72], [0.66, 0.42, 1.0]);
    const showerMesh = addShower([1.15, 1.0, -0.95], [0.62, 1.9, 0.62]);
    placeServices();
    registerBox([-0.85, 0.54, 1.12], [1.2, 0.86, 0.5], {
      mesh: kitchenMesh,
      movable: true,
      detail: () => "Kitchen counter. The sink takes hot and cold water and a drain. The outlet above it is the one the range cord uses.",
    });
    registerBox([-0.4, 0.12, -0.15], [0.8, 0.08, 0.75], {
      mesh: rugMesh,
      movable: true,
      detail: () => "Living rug. The front door swings outside, so the open leaf stays off this rug.",
    });
    registerBox([-1.02, 0.48, 0.5], [0.5, 0.8, 0.85], {
      mesh: deskMesh,
      movable: true,
      detail: () => "Office desk. Its cord runs along the floor and the plug seats in the west-wall outlet.",
    });
    registerBox([1.02, 0.32, 0.72], [0.7, 0.5, 1.05], {
      mesh: bedMesh,
      movable: true,
      detail: () => "Bedroom bed. The bedroom outlet is on the east wall, past the head of the bed.",
    });
    registerBox([1.15, 1.0, -0.95], [0.7, 1.95, 0.7], {
      mesh: showerMesh,
      movable: true,
      detail: () => "Shower. Hot and cold meet at the valve, and the drain leaves the pan. There is no tub.",
    });
    registerBox([-0.55, 1.1, -HALF], [1.0, 2.1, 0.24], {
      detail: () => "Front metal door. F or right click opens it outward, away from the rug.",
    });
  }

  function makePlywoodTexture() {
    const size = 256;
    const image = document.createElement("canvas");
    image.width = size;
    image.height = size;
    const ctx = image.getContext("2d");
    const pixels = ctx.createImageData(size, size);
    const data = pixels.data;
    for (let y = 0; y < size; y += 1) {
      for (let x = 0; x < size; x += 1) {
        const index = (y * size + x) * 4;
        let red = 255;
        let green = 255;
        let blue = 255;
        if (y >= 28 && y < 196) {
          const wave = Math.sin(y * 0.55) * 0.045 + Math.sin(x * 0.11 + y * 0.04) * 0.03;
          const line = Math.sin(y * 2.1 + Math.sin(x * 0.03) * 5) > 0.9 ? -0.07 : 0;
          const knot = Math.hypot(x - 70, y - 110) < 14 || Math.hypot(x - 180, y - 70) < 8 ? -0.1 : 0;
          red = (0.79 + wave + line + knot) * 255;
          green = (0.61 + wave * 0.75 + line) * 255;
          blue = (0.36 + wave * 0.4) * 255;
        } else if (y >= 214 && y < 250) {
          const ply = Math.floor((y - 214) / 4) % 2;
          if (ply === 0) {
            red = 214;
            green = 168;
            blue = 96;
          } else {
            red = 74;
            green = 46;
            blue = 24;
          }
        }
        data[index] = Math.max(0, Math.min(255, red));
        data[index + 1] = Math.max(0, Math.min(255, green));
        data[index + 2] = Math.max(0, Math.min(255, blue));
        data[index + 3] = 255;
      }
    }
    ctx.putImageData(pixels, 0, 0);
    const tex = textureFrom(image);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return tex;
  }

  function placeDefaults() {
    plywoodTex = makePlywoodTexture();
    ground();
    placeHouse();
    const layers = [
      ["topsoil", 0.4, [0.36, 0.46, 0.24]],
      ["clay", 2, [0.45, 0.32, 0.22]],
      ["water", 4, [0.25, 0.45, 0.62]],
      ["bedrock", 12, [0.32, 0.33, 0.36]],
    ];
    let cursor = 0;
    layers.forEach(([name, depth]) => {
      cursor -= depth;
      const color = layers.find((row) => row[0] === name)[2];
      paintBox([0, cursor + depth * 0.5, 0], [18, depth, 18], color, "layer", name);
    });
  }

  function textureFrom(source) {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return tex;
  }

  function fittedCanvas(source, maxSize) {
    const width = source.videoWidth || source.naturalWidth || source.width;
    const height = source.videoHeight || source.naturalHeight || source.height;
    const scale = Math.min(1, maxSize / Math.max(width, height));
    const canvasFit = document.createElement("canvas");
    canvasFit.width = Math.max(1, Math.round(width * scale));
    canvasFit.height = Math.max(1, Math.round(height * scale));
    canvasFit.getContext("2d").drawImage(source, 0, 0, canvasFit.width, canvasFit.height);
    return canvasFit;
  }

  function sceneBytes(scene) {
    let total = 0;
    scene.objects.forEach((mesh) => {
      total += mesh.positions.byteLength + mesh.uvs.byteLength + mesh.colors.byteLength + mesh.indices.byteLength;
      if (mesh.texture && mesh.texture !== blank && mesh.texture !== plywoodTex) total += 1024 * 1024 * 4;
    });
    return total;
  }

  function rememberCamera(scene) {
    scene.camera = {
      eye: { x: eye.x, y: eye.y, z: eye.z },
      yaw,
      pitch,
      velocityY,
      onGround,
      orbitYaw,
      orbitPitch,
      orbitDist,
      orbitTarget: { x: orbitTarget.x, y: orbitTarget.y, z: orbitTarget.z },
      mode,
    };
  }

  function applyCamera(scene) {
    const cam = scene.camera;
    if (!cam) return;
    eye.x = cam.eye.x;
    eye.y = cam.eye.y;
    eye.z = cam.eye.z;
    yaw = cam.yaw;
    pitch = cam.pitch;
    velocityY = cam.velocityY;
    onGround = cam.onGround;
    orbitYaw = cam.orbitYaw;
    orbitPitch = cam.orbitPitch;
    orbitDist = cam.orbitDist;
    orbitTarget = { x: cam.orbitTarget.x, y: cam.orbitTarget.y, z: cam.orbitTarget.z };
    mode = cam.mode;
  }

  function renderSceneList() {
    const root = document.getElementById("renders");
    if (!root) return;
    root.replaceChildren();
    scenes.forEach((scene) => {
      const row = document.createElement("div");
      row.className = "render-row";
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = scene.name;
      button.title = scene.name;
      if (scene === activeScene) button.className = "current";
      button.onclick = () => showScene(scene);
      row.appendChild(button);
      if (!scene.house) {
        const close = document.createElement("button");
        close.type = "button";
        close.className = "close";
        close.textContent = "Close";
        close.onclick = () => closeScene(scene);
        row.appendChild(close);
      }
      root.appendChild(row);
    });
  }

  function showScene(scene) {
    if (!scene || scene === activeScene) return;
    if (activeScene) rememberCamera(activeScene);
    activeScene = scene;
    objects = scene.objects;
    applyCamera(scene);
    scenes.forEach((item) => {
      item.objects.forEach((mesh) => {
        if (!mesh.video) return;
        if (item === scene) mesh.video.play().catch(() => {});
        else mesh.video.pause();
      });
    });
    renderSceneList();
    frameDirty = true;
    batchDirty = true;
    showDetail(scene.house
      ? "House render. Additions stay on this one. New render starts another."
      : `${scene.name}. Additions stay on this render. New render starts another.`);
  }

  function canAddRender() {
    const used = scenes.reduce((sum, scene) => sum + sceneBytes(scene), 0);
    if (used > renderBudget) {
      showDetail("This machine is holding as many renders as it should. Close one on the right before adding another.");
      return false;
    }
    return true;
  }

  function beginRender(name) {
    if (!canAddRender()) return null;
    if (activeScene) rememberCamera(activeScene);
    const fresh = [];
    const scene = {
      id: nextSceneId,
      name,
      objects: fresh,
      house: false,
      drops: 0,
      camera: {
        eye: { x: 0, y: standHeight, z: -3.2 },
        yaw: Math.PI,
        pitch: 0,
        velocityY: 0,
        onGround: true,
        orbitYaw: Math.PI - 0.4,
        orbitPitch: 0.9,
        orbitDist: 6,
        orbitTarget: { x: 0, y: 1, z: 0 },
        mode: "orbit",
      },
    };
    nextSceneId += 1;
    scenes.push(scene);
    activeScene = scene;
    objects = fresh;
    ground();
    applyCamera(scene);
    renderSceneList();
    return scene;
  }

  function contentEdge(scene) {
    let edge = -Infinity;
    scene.objects.forEach((mesh) => {
      if (!mesh.bounds || mesh.lines || mesh.kind === "ground" || mesh.kind === "layer") return;
      if (mesh.bounds.max[0] > edge) edge = mesh.bounds.max[0];
    });
    return edge;
  }

  function releaseMesh(mesh) {
    if (mesh.video) {
      mesh.video.pause();
      mesh.video.removeAttribute("src");
      mesh.video.load();
    }
    if (mesh.live) liveVideos = Math.max(0, liveVideos - 1);
    gl.deleteBuffer(mesh.posBuf);
    gl.deleteBuffer(mesh.uvBuf);
    gl.deleteBuffer(mesh.colorBuf);
    gl.deleteBuffer(mesh.indexBuf);
    if (mesh.texture && mesh.texture !== blank && mesh.texture !== plywoodTex) gl.deleteTexture(mesh.texture);
  }

  function closeScene(scene) {
    if (!scene || scene.house) return;
    scene.objects.forEach(releaseMesh);
    const index = scenes.indexOf(scene);
    if (index >= 0) scenes.splice(index, 1);
    for (let entry = pickables.length - 1; entry >= 0; entry -= 1) {
      if (pickables[entry].sceneId === scene.id) pickables.splice(entry, 1);
    }
    const house = scenes.find((item) => item.house);
    if (activeScene === scene) {
      activeScene = null;
      showScene(house);
    } else {
      renderSceneList();
    }
  }

  function adoptHouse() {
    const scene = { id: 1, name: "House", objects, house: true, drops: 0 };
    nextSceneId = 2;
    rememberCamera(scene);
    scenes.push(scene);
    activeScene = scene;
    renderSceneList();
  }

  function mapMesh(source) {
    const imgW = source.naturalWidth || source.videoWidth || source.width || 1;
    const imgH = source.naturalHeight || source.videoHeight || source.height || 1;
    const longSide = 96;
    const spanX = imgW >= imgH ? longSide : longSide * (imgW / imgH);
    const spanZ = imgW >= imgH ? longSide * (imgH / imgW) : longSide;
    const cols = 80;
    const rows = 80;
    const sample = document.createElement("canvas");
    sample.width = cols;
    sample.height = rows;
    const ctx = sample.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(source, 0, 0, cols, rows);
    const pixels = ctx.getImageData(0, 0, cols, rows).data;
    const positions = [];
    const uvs = [];
    const colors = [];
    const indices = [];
    const heights = new Float32Array(cols * rows);
    const baseY = 0.08;
    for (let y = 0; y < rows; y += 1) {
      for (let x = 0; x < cols; x += 1) {
        const pixel = (y * cols + x) * 4;
        const luma = (pixels[pixel] * 0.3 + pixels[pixel + 1] * 0.59 + pixels[pixel + 2] * 0.11) / 255;
        const height = baseY + (1 - luma) * 0.22;
        heights[y * cols + x] = height;
        positions.push((x / (cols - 1) - 0.5) * spanX, height, (y / (rows - 1) - 0.5) * spanZ);
        uvs.push(x / (cols - 1), 1 - y / (rows - 1));
        colors.push(1, 1, 1);
      }
    }
    for (let y = 0; y < rows - 1; y += 1) {
      for (let x = 0; x < cols - 1; x += 1) {
        const index = y * cols + x;
        indices.push(index, index + 1, index + cols, index + 1, index + cols + 1, index + cols);
      }
    }
    return { positions, uvs, colors, indices, heights, cols, rows, spanX, spanZ };
  }

  function sampleMap(x, z) {
    let found = null;
    for (let index = 0; index < objects.length; index += 1) {
      if (objects[index].kind === "map") found = objects[index];
    }
    if (!found || !found.heights) return null;
    const u = (x / found.mapSpanX) + 0.5;
    const v = (z / found.mapSpanZ) + 0.5;
    if (u < 0 || v < 0 || u > 1 || v > 1) return null;
    const col = Math.min(found.mapCols - 1, Math.max(0, Math.round(u * (found.mapCols - 1))));
    const row = Math.min(found.mapRows - 1, Math.max(0, Math.round(v * (found.mapRows - 1))));
    return found.heights[row * found.mapCols + col];
  }

  function reliefMesh(source, offsetX, zBase) {
    const sample = document.createElement("canvas");
    sample.width = GRID;
    sample.height = GRID;
    const ctx = sample.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(source, 0, 0, GRID, GRID);
    const pixels = ctx.getImageData(0, 0, GRID, GRID).data;
    const width = source.videoWidth || source.naturalWidth || source.width || 1;
    const height = source.videoHeight || source.naturalHeight || source.height || 1;
    const span = 4;
    const tall = span * (height / width);
    const positions = [];
    const uvs = [];
    const colors = [];
    const indices = [];
    for (let y = 0; y < GRID; y += 1) {
      for (let x = 0; x < GRID; x += 1) {
        const pixel = (y * GRID + x) * 4;
        const luma = (pixels[pixel] * 0.3 + pixels[pixel + 1] * 0.59 + pixels[pixel + 2] * 0.11) / 255;
        positions.push((x / (GRID - 1) - 0.5) * span + offsetX, (1 - y / (GRID - 1)) * tall, zBase - luma * 0.7);
        uvs.push(x / (GRID - 1), 1 - y / (GRID - 1));
        colors.push(1, 1, 1);
      }
    }
    for (let y = 0; y < GRID - 1; y += 1) {
      for (let x = 0; x < GRID - 1; x += 1) {
        const index = y * GRID + x;
        indices.push(index, index + 1, index + GRID, index + 1, index + GRID + 1, index + GRID);
      }
    }
    return { positions, uvs, colors, indices };
  }

  function placePictureThings(source, spanX, spanZ) {
    const imgW = source.naturalWidth || source.width;
    const imgH = source.naturalHeight || source.height;
    if (!imgW || !imgH) return;
    dropKind("seen");
    const sample = document.createElement("canvas");
    sample.width = imgW;
    sample.height = imgH;
    const ctx = sample.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(source, 0, 0, imgW, imgH);
    const pixels = ctx.getImageData(0, 0, imgW, imgH).data;
    const count = imgW * imgH;
    const luma = new Float32Array(count);
    for (let index = 0; index < count; index += 1) {
      const pixel = index * 4;
      luma[index] = pixels[pixel] * 0.3 + pixels[pixel + 1] * 0.59 + pixels[pixel + 2] * 0.11;
    }
    const stride = imgW + 1;
    const sum = new Float64Array(stride * (imgH + 1));
    for (let y = 1; y <= imgH; y += 1) {
      let row = 0;
      const sourceRow = (y - 1) * imgW;
      for (let x = 1; x <= imgW; x += 1) {
        row += luma[sourceRow + x - 1];
        sum[y * stride + x] = sum[(y - 1) * stride + x] + row;
      }
    }
    const areaSum = (x0, y0, x1, y1) => sum[y1 * stride + x1] - sum[y0 * stride + x1] - sum[y1 * stride + x0] + sum[y0 * stride + x0];
    const mpp = spanX / imgW;
    const toX = (px) => (px / Math.max(1, imgW - 1) - 0.5) * spanX;
    const toZ = (py) => (py / Math.max(1, imgH - 1) - 0.5) * spanZ;
    const localMean = (x, y, radius) => {
      const x0 = Math.max(0, x - radius);
      const y0 = Math.max(0, y - radius);
      const x1 = Math.min(imgW, x + radius + 1);
      const y1 = Math.min(imgH, y + radius + 1);
      return areaSum(x0, y0, x1, y1) / Math.max(1, (x1 - x0) * (y1 - y0));
    };
    const isWoods = (x, y) => {
      if (x < 0 || y < 0 || x >= imgW || y >= imgH) return false;
      const value = luma[y * imgW + x];
      return value < 96 && Math.abs(value - localMean(x, y, 3)) > 11;
    };
    const woodsAt = (x, y) => {
      let wood = 0;
      let total = 0;
      for (let yy = y - 12; yy <= y + 12; yy += 3) {
        for (let xx = x - 12; xx <= x + 12; xx += 3) {
          total += 1;
          if (isWoods(xx, yy)) wood += 1;
        }
      }
      return wood / Math.max(1, total);
    };
    const windowW = 36;
    const windowH = 26;
    const pad = 16;
    const step = 6;
    const cols = Math.floor((imgW - windowW) / step);
    const rows = Math.floor((imgH - windowH) / step);
    const marks = new Uint8Array(Math.max(0, cols * rows));
    for (let cy = 0; cy < rows; cy += 1) {
      for (let cx = 0; cx < cols; cx += 1) {
        const x = cx * step;
        const y = cy * step;
        if (x < pad || y < pad || x + windowW + pad >= imgW || y + windowH + pad >= imgH) continue;
        const inner = windowW * windowH;
        const mean = areaSum(x, y, x + windowW, y + windowH) / inner;
        const outer = (windowW + pad * 2) * (windowH + pad * 2);
        const ring = (areaSum(x - pad, y - pad, x + windowW + pad, y + windowH + pad) - mean * inner) / (outer - inner);
        if ((ring - mean > 10 && mean > 40 && mean < 130) || mean > 150) marks[cy * cols + cx] = 1;
      }
    }
    const seen = new Uint8Array(marks.length);
    const footprints = [];
    for (let cy = 0; cy < rows; cy += 1) {
      for (let cx = 0; cx < cols; cx += 1) {
        const start = cy * cols + cx;
        if (!marks[start] || seen[start]) continue;
        const stack = [cx, cy];
        seen[start] = 1;
        let minX = cx;
        let maxX = cx;
        let minY = cy;
        let maxY = cy;
        let cells = 0;
        while (stack.length) {
          const y = stack.pop();
          const x = stack.pop();
          cells += 1;
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
          for (let yy = y - 1; yy <= y + 1; yy += 1) {
            for (let xx = x - 1; xx <= x + 1; xx += 1) {
              if (xx < 0 || yy < 0 || xx >= cols || yy >= rows) continue;
              const index = yy * cols + xx;
              if (marks[index] && !seen[index]) {
                seen[index] = 1;
                stack.push(xx, yy);
              }
            }
          }
        }
        if (cells < 3) continue;
        const x0 = minX * step;
        const y0 = minY * step;
        const x1 = Math.min(imgW - 1, maxX * step + windowW);
        const y1 = Math.min(imgH - 1, maxY * step + windowH);
        const width = (x1 - x0) * mpp;
        const depth = (y1 - y0) * mpp;
        const area = width * depth;
        if (area < 26 || area > 420 || Math.max(width, depth) / Math.max(0.5, Math.min(width, depth)) > 4.8) continue;
        const centerX = (x0 + x1) * 0.5;
        const centerY = (y0 + y1) * 0.5;
        if (woodsAt(centerX, centerY) > 0.55) continue;
        let red = 0;
        let green = 0;
        let blue = 0;
        let samples = 0;
        let brightMinX = imgW;
        let brightMaxX = 0;
        let brightMinY = imgH;
        let brightMaxY = 0;
        let brightCount = 0;
        for (let y = y0; y <= y1; y += 2) {
          for (let x = x0; x <= x1; x += 2) {
            const pixel = (y * imgW + x) * 4;
            red += pixels[pixel];
            green += pixels[pixel + 1];
            blue += pixels[pixel + 2];
            samples += 1;
            if (luma[y * imgW + x] > 165) {
              brightCount += 1;
              if (x < brightMinX) brightMinX = x;
              if (x > brightMaxX) brightMaxX = x;
              if (y < brightMinY) brightMinY = y;
              if (y > brightMaxY) brightMaxY = y;
            }
          }
        }
        const color = samples
          ? [red / samples / 255, green / samples / 255, blue / samples / 255]
          : [0.45, 0.42, 0.38];
        let footprint = { x0, y0, x1, y1, width, depth, area, color };
        const brightW = (brightMaxX - brightMinX) * mpp;
        const brightD = (brightMaxY - brightMinY) * mpp;
        if (brightCount > 12 && brightW * brightD > 10 && Math.max(brightW, brightD) / Math.max(0.4, Math.min(brightW, brightD)) > 2.1) {
          footprint = {
            x0: brightMinX,
            y0: brightMinY,
            x1: brightMaxX,
            y1: brightMaxY,
            width: Math.max(brightW, 3.4),
            depth: Math.max(brightD, 3.4),
            area: Math.max(brightW, 3.4) * Math.max(brightD, 3.4),
            color,
            bright: true,
          };
        }
        footprints.push(footprint);
      }
    }
    footprints.sort((a, b) => b.area - a.area);
    const kept = [];
    footprints.forEach((spot) => {
      const cx = (spot.x0 + spot.x1) * 0.5;
      const cy = (spot.y0 + spot.y1) * 0.5;
      const inside = kept.some((other) => cx >= other.x0 && cx <= other.x1 && cy >= other.y0 && cy <= other.y1);
      if (!inside) kept.push(spot);
    });
    const names = {};
    const blocks = [];
    const placeSolid = (label, spot, height) => {
      names[label] = (names[label] || 0) + 1;
      const title = names[label] === 1 ? label : `${label} ${names[label]}`;
      const cx = toX((spot.x0 + spot.x1) * 0.5);
      const cz = toZ((spot.y0 + spot.y1) * 0.5);
      if (Math.abs(cx) < HALF + 0.3 && Math.abs(cz) < HALF + 0.3) return;
      const sx = Math.max(spot.width, 3.4);
      const sz = Math.max(spot.depth, 3.2);
      const base = sampleMap(cx, cz);
      const groundY = base == null ? 0.1 : base;
      const mesh = new MeshBuilder();
      const wall = shade(spot.color, -0.14);
      mesh.box([cx, groundY + height * 0.5, cz], [sx, height, sz], wall, "wall");
      mesh.box([cx, groundY + height + 0.16, cz], [sx + 0.35, 0.32, sz + 0.35], spot.color, "roof");
      if (label === "Barn") {
        mesh.box([cx, groundY + height + 0.7, cz], [sx * 0.72, 0.7, sz * 0.72], shade(spot.color, -0.05), "ridge");
      }
      if (label === "Vehicle") {
        mesh.box([cx, groundY + 1.15, cz - sz * 0.12], [sx * 0.72, 0.7, sz * 0.42], shade(spot.color, -0.2), "cab");
      }
      const built = mesh.finish("seen", title);
      built.item = true;
      built.seat = "stay";
      built.blocks = label !== "Tree";
      registerBox([cx, groundY + height * 0.5, cz], [sx, height + 0.4, sz], {
        mesh: built,
        movable: true,
        seat: "stay",
        detail: () => `${title}, read from the picture and set where it sits.`,
      });
      blocks.push({ cx, cz, hx: sx * 0.5 + 0.4, hz: sz * 0.5 + 0.4 });
    };
    kept.slice(0, 24).forEach((spot) => {
      const long = Math.max(spot.width, spot.depth);
      const short = Math.min(spot.width, spot.depth);
      const redder = spot.color[0] > spot.color[1] + 0.03 && spot.color[0] > spot.color[2];
      let label = "House";
      let height = 2.7;
      if (spot.bright && long >= 8) {
        label = short >= 6.2 ? "Double-wide" : "Trailer";
        height = short >= 6.2 ? 2.8 : 2.45;
      } else if (spot.area >= 90 || (long >= 12 && short >= 8)) {
        label = redder ? "Barn" : "House";
        height = label === "Barn" ? 4.4 : 3.1;
      } else if (spot.area < 42 && long < 8) {
        label = "Shed";
        height = 2.2;
      }
      placeSolid(label, spot, height);
    });
    let trees = 0;
    const gap = Math.max(8, Math.round(4.2 / mpp));
    for (let y = gap; y < imgH - gap && trees < 210; y += gap) {
      for (let x = gap; x < imgW - gap && trees < 210; x += gap) {
        if (!isWoods(x, y)) continue;
        const cx = toX(x);
        const cz = toZ(y);
        if (Math.abs(cx) < HALF + 0.4 && Math.abs(cz) < HALF + 0.4) continue;
        if (blocks.some((spot) => Math.abs(spot.cx - cx) < spot.hx && Math.abs(spot.cz - cz) < spot.hz)) continue;
        const wobble = ((x * 13 + y * 7) % 10) / 10;
        const trunk = 1.5 + wobble * 2.4;
        const canopy = 1.5 + wobble * 2.1;
        const pixel = (y * imgW + x) * 4;
        const color = [
          pixels[pixel] / 255 * 0.25 + 0.1,
          pixels[pixel + 1] / 255 * 0.4 + 0.16,
          pixels[pixel + 2] / 255 * 0.15 + 0.06,
        ];
        const base = sampleMap(cx, cz);
        const groundY = base == null ? 0.1 : base;
        const mesh = new MeshBuilder();
        mesh.box([cx, groundY + trunk * 0.5, cz], [0.28, trunk, 0.28], [0.34, 0.24, 0.14], "trunk");
        mesh.box(
          [cx + (wobble - 0.5) * 0.4, groundY + trunk + canopy * 0.28, cz],
          [canopy, canopy * 0.62, canopy * 0.86],
          color,
          "canopy",
        );
        const built = mesh.finish("seen", "Tree");
        built.item = true;
        built.seat = "stay";
        built.blocks = false;
        trees += 1;
      }
    }
    const counts = Object.keys(names).map((label) => `${names[label]} ${label.toLowerCase()}${names[label] === 1 ? "" : "s"}`);
    const treeWord = trees === 1 ? "tree" : "trees";
    showDetail(`${counts.length ? counts.join(", ") : "No buildings"} and ${trees} ${treeWord} were read from the picture. Walk out across them.`);
  }

  function placeMedia(file) {
    const scene = activeScene;
    if (!scene || !canAddRender()) return;
    if (!scene.house && scene.drops === 0) {
      scene.name = file.name;
      renderSceneList();
    }
    const edge = contentEdge(scene);
    const offsetX = edge === -Infinity ? 0 : edge + 2.4;
    scene.drops += 1;
    const url = URL.createObjectURL(file);
    const bucket = scene.objects;
    const finishMedia = (mesh, texture, kind, video, ground) => {
      const showing = objects;
      objects = bucket;
      if (kind === "map") dropKind("map");
      const built = addObject({
        ...mesh,
        texture,
        useTex: 1,
        kind,
        name: file.name,
        video: video || null,
        live: Boolean(video),
        meta: { file: file.name, kind, offsetX },
      });
      if (ground) {
        built.heights = mesh.heights;
        built.mapCols = mesh.cols;
        built.mapRows = mesh.rows;
        built.mapSpanX = mesh.spanX;
        built.mapSpanZ = mesh.spanZ;
        built.item = false;
      } else if (scene.house) {
        attachCord([offsetX, 0.25, 0.2], file.name);
      }
      objects = showing;
      if (activeScene === scene) {
        showDetail(kind === "map"
          ? `${file.name} is the ground. Walk out the door and across the whole picture.`
          : `${file.name} was added to ${scene.name}.`);
      }
    };
    const imageFile = file.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp)$/i.test(file.name || "");
    const videoFile = file.type.startsWith("video/") || /\.(mp4|webm|mov|m4v)$/i.test(file.name || "");
    if (videoFile) {
      const video = document.createElement("video");
      video.src = url;
      video.muted = true;
      video.loop = true;
      video.playsInline = true;
      video.addEventListener("loadeddata", () => {
        const poster = fittedCanvas(video, MAX_TEXTURE);
        const mesh = reliefMesh(video, offsetX, 0);
        const useLive = liveVideos < MAX_LIVE_VIDEOS;
        if (useLive) {
          liveVideos += 1;
          if (activeScene === scene) video.play().catch(() => {});
        }
        finishMedia(mesh, textureFrom(useLive ? video : poster), "video", useLive ? video : null);
        if (!useLive) {
          showDetail(`${file.name} was added to ${scene.name} as a still. Two videos can play at once.`);
        }
      });
      return;
    }
    if (!imageFile && file.type && !file.type.startsWith("image/")) {
      showDetail("Drop a picture or a video.");
      return;
    }
    const image = new Image();
    image.onload = () => {
      const fitted = fittedCanvas(image, MAX_TEXTURE);
      const groundMesh = mapMesh(image);
      finishMedia(groundMesh, textureFrom(fitted), "map", null, true);
      placePictureThings(image, groundMesh.spanX, groundMesh.spanZ);
    };
    image.onerror = () => showDetail("That picture did not open.");
    image.src = url;
  }

  let viewW = 0;
  let viewH = 0;
  function resize() {
    const width = Math.max(1, Math.floor(canvas.clientWidth * pixelScale));
    const height = Math.max(1, Math.floor(canvas.clientHeight * pixelScale));
    if (width === viewW && height === viewH) return;
    viewW = width;
    viewH = height;
    canvas.width = width;
    canvas.height = height;
    gl.viewport(0, 0, width, height);
  }

  function layerVisible(mesh) {
    return !mesh.layer || layerOn[mesh.layer] !== false;
  }

  function drawOne(mesh, mvp) {
    if (!layerVisible(mesh)) return;
    if (mesh.video && mesh.video.readyState >= 2 && mesh.video.currentTime !== mesh.videoStamp) {
      mesh.videoStamp = mesh.video.currentTime;
      gl.bindTexture(gl.TEXTURE_2D, mesh.texture);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, mesh.video);
    }
    drawMesh(mesh, mvp, cutOn && !mesh.lines ? 1 : 0);
    if (cutOn && hasStencil && !mesh.lines && mesh.alpha >= 0.9 && planeHits(mesh)) fillSection(mesh, mvp);
  }

  function clearBatches() {
    batches.forEach((mesh) => {
      gl.deleteBuffer(mesh.posBuf);
      gl.deleteBuffer(mesh.uvBuf);
      gl.deleteBuffer(mesh.colorBuf);
      gl.deleteBuffer(mesh.indexBuf);
    });
    batches.length = 0;
    objects.forEach((mesh) => { mesh.batched = false; });
  }

  function rebuildBatches() {
    if (!batchDirty) return;
    batchDirty = false;
    clearBatches();
    if (cutOn) return;
    const groups = [];
    objects.forEach((mesh) => {
      if (mesh.lines || mesh.video || mesh.dynamic || mesh.alpha < 0.9 || !mesh.positions.length) return;
      if (mesh.texture && mesh.texture._silvaId == null) mesh.texture._silvaId = batches.length + objects.length + Math.random();
      const key = `${mesh.useTex}:${mesh.texture && mesh.texture._silvaId}:${mesh.layer || ""}`;
      const incoming = mesh.positions.length / 3;
      let group = groups.find((item) => item.key === key && item.vertexCount + incoming < 65000);
      if (!group) {
        group = {
          key,
          useTex: mesh.useTex,
          texture: mesh.texture,
          layer: mesh.layer || "",
          positions: [],
          uvs: [],
          colors: [],
          indices: [],
          vertexCount: 0,
        };
        groups.push(group);
      }
      const start = group.vertexCount;
      for (let index = 0; index < mesh.positions.length; index += 1) group.positions.push(mesh.positions[index]);
      for (let index = 0; index < mesh.uvs.length; index += 1) group.uvs.push(mesh.uvs[index]);
      for (let index = 0; index < mesh.colors.length; index += 1) group.colors.push(mesh.colors[index]);
      for (let index = 0; index < mesh.indices.length; index += 1) group.indices.push(start + mesh.indices[index]);
      group.vertexCount += mesh.positions.length / 3;
      mesh.batched = true;
    });
    groups.forEach((group) => {
      if (!group.indices.length) return;
      const mesh = {
        positions: new Float32Array(group.positions),
        uvs: new Float32Array(group.uvs),
        colors: new Float32Array(group.colors),
        indices: new Uint16Array(group.indices),
        texture: group.texture,
        useTex: group.useTex,
        alpha: 1,
        layer: group.layer,
        lines: false,
        kind: "batch",
        name: "batch",
      };
      mesh.posBuf = gl.createBuffer();
      mesh.uvBuf = gl.createBuffer();
      mesh.colorBuf = gl.createBuffer();
      mesh.indexBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.posBuf);
      gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.uvBuf);
      gl.bufferData(gl.ARRAY_BUFFER, mesh.uvs, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.colorBuf);
      gl.bufferData(gl.ARRAY_BUFFER, mesh.colors, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mesh.indexBuf);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW);
      batches.push(mesh);
    });
  }

  function draw(now) {
    requestAnimationFrame(draw);
    let doorBusy = false;
    for (let index = 0; index < doors.length; index += 1) {
      if (Math.abs(doors[index].target - doors[index].open) > 0.001) {
        doorBusy = true;
        break;
      }
    }
    let videoBusy = false;
    for (let index = 0; index < objects.length; index += 1) {
      const mesh = objects[index];
      if (mesh.video && mesh.video.readyState >= 2 && mesh.video.currentTime !== mesh.videoStamp) {
        videoBusy = true;
        break;
      }
    }
    if (!frameDirty && !keys.size && !dragging && !grab && !doorBusy && !videoBusy) return;
    if (now - lastFrame < frameMs) return;
    const step = Math.min(0.05, (now - lastFrame) / 1000);
    lastFrame = now;
    if (mode === "walk") moveWalk(step);
    else moveOrbit(step);
    updateDoors(step);
    resize();
    rebuildBatches();
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.CULL_FACE);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0.07, 0.08, 0.1, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | (hasStencil ? gl.STENCIL_BUFFER_BIT : 0));
    const mvp = cameraMvp();
    if (!cutOn && batches.length) {
      batches.forEach((mesh) => drawOne(mesh, mvp));
      objects.forEach((mesh) => {
        if (mesh.batched && !mesh.dynamic) return;
        drawOne(mesh, mvp);
      });
    } else {
      objects.forEach((mesh) => drawOne(mesh, mvp));
    }
    frameDirty = keys.size > 0 || dragging || !!grab || doorBusy || videoBusy;
  }

  function drawMesh(mesh, mvp, glow) {
    gl.uniformMatrix4fv(loc.mvp, false, mvp);
    gl.uniform1f(loc.clip, clip);
    gl.uniform1f(loc.cutOn, cutOn ? 1 : 0);
    gl.uniform1f(loc.cutAxis, cutAxis);
    gl.uniform1f(loc.cut, cutValue);
    gl.uniform1f(loc.flip, cutFlip ? 1 : 0);
    gl.uniform1f(loc.glow, glow);
    gl.uniform1f(loc.edge, cutEdge);
    gl.uniform1f(loc.alpha, mesh.alpha);
    gl.uniform1f(loc.useTex, mesh.useTex);
    gl.bindTexture(gl.TEXTURE_2D, mesh.texture);
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.posBuf);
    gl.enableVertexAttribArray(loc.pos);
    gl.vertexAttribPointer(loc.pos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.uvBuf);
    gl.enableVertexAttribArray(loc.uv);
    gl.vertexAttribPointer(loc.uv, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.colorBuf);
    gl.enableVertexAttribArray(loc.color);
    gl.vertexAttribPointer(loc.color, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mesh.indexBuf);
    gl.drawElements(mesh.lines ? gl.LINES : gl.TRIANGLES, mesh.indices.length, gl.UNSIGNED_SHORT, 0);
  }

  function planeHits(mesh) {
    if (!mesh.bounds) return false;
    return cutValue >= mesh.bounds.min[cutAxis] && cutValue <= mesh.bounds.max[cutAxis];
  }

  function fillSection(mesh, mvp) {
    const box = mesh.bounds;
    const pad = 0.03;
    const minY = box.min[1] - pad;
    const maxY = box.max[1] + pad;
    const minZ = box.min[2] - pad;
    const maxZ = box.max[2] + pad;
    const minX = box.min[0] - pad;
    const maxX = box.max[0] + pad;
    const quad = cutAxis === 0
      ? [cutValue, minY, minZ, cutValue, maxY, minZ, cutValue, maxY, maxZ, cutValue, minY, maxZ]
      : cutAxis === 1
        ? [minX, cutValue, minZ, maxX, cutValue, minZ, maxX, cutValue, maxZ, minX, cutValue, maxZ]
        : [minX, minY, cutValue, maxX, minY, cutValue, maxX, maxY, cutValue, minX, maxY, cutValue];
    capPositions.set(quad);
    const tint = mesh.capColor || [0.5, 0.52, 0.55];
    for (let vertex = 0; vertex < 4; vertex += 1) {
      capColors[vertex * 3] = tint[0];
      capColors[vertex * 3 + 1] = tint[1];
      capColors[vertex * 3 + 2] = tint[2];
    }
    gl.enable(gl.STENCIL_TEST);
    gl.clear(gl.STENCIL_BUFFER_BIT);
    gl.colorMask(false, false, false, false);
    gl.depthMask(false);
    gl.disable(gl.DEPTH_TEST);
    gl.stencilMask(0xff);
    gl.stencilFunc(gl.ALWAYS, 0, 0xff);
    gl.stencilOpSeparate(gl.FRONT, gl.KEEP, gl.KEEP, gl.INCR_WRAP);
    gl.stencilOpSeparate(gl.BACK, gl.KEEP, gl.KEEP, gl.DECR_WRAP);
    drawMesh(mesh, mvp, 0);
    gl.colorMask(true, true, true, true);
    gl.depthMask(true);
    gl.enable(gl.DEPTH_TEST);
    gl.stencilFunc(gl.NOTEQUAL, 0, 0xff);
    gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(-1, -1);
    gl.uniform1f(loc.cutOn, 0);
    gl.uniform1f(loc.glow, 0);
    gl.uniform1f(loc.useTex, 0);
    gl.uniform1f(loc.alpha, 1);
    gl.bindTexture(gl.TEXTURE_2D, blank);
    gl.bindBuffer(gl.ARRAY_BUFFER, capPosBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, capPositions);
    gl.vertexAttribPointer(loc.pos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, capUvBuf);
    gl.vertexAttribPointer(loc.uv, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, capColorBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, capColors);
    gl.vertexAttribPointer(loc.color, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, capIndexBuf);
    gl.drawElements(gl.TRIANGLES, 6, gl.UNSIGNED_SHORT, 0);
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.disable(gl.STENCIL_TEST);
  }

  function moveWalk(dt) {
    if (keys.has("arrowleft")) yaw -= 1.7 * dt;
    if (keys.has("arrowright")) yaw += 1.7 * dt;
    const sneaking = keys.has("shift");
    const speed = (sneaking ? 1.4 : 4.3) * dt;
    const fx = Math.sin(yaw);
    const fz = -Math.cos(yaw);
    const rx = Math.cos(yaw);
    const rz = Math.sin(yaw);
    let moveX = 0;
    let moveZ = 0;
    if (keys.has("w")) { moveX += fx * speed; moveZ += fz * speed; }
    if (keys.has("s")) { moveX -= fx * speed; moveZ -= fz * speed; }
    if (keys.has("a")) { moveX -= rx * speed; moveZ -= rz * speed; }
    if (keys.has("d")) { moveX += rx * speed; moveZ += rz * speed; }
    const hitsBody = (x, z) => {
      const radius = 0.34;
      for (let index = 0; index < objects.length; index += 1) {
        const mesh = objects[index];
        if (!mesh.blocks || !mesh.bounds || mesh.bounds.max[1] < 0.5) continue;
        const bounds = mesh.bounds;
        if (x > bounds.min[0] - radius && x < bounds.max[0] + radius
          && z > bounds.min[2] - radius && z < bounds.max[2] + radius) return true;
      }
      return false;
    };
    if (moveX || moveZ) {
      if (!hitsBody(eye.x + moveX, eye.z + moveZ)) {
        eye.x += moveX;
        eye.z += moveZ;
      } else if (!hitsBody(eye.x + moveX, eye.z)) {
        eye.x += moveX;
      } else if (!hitsBody(eye.x, eye.z + moveZ)) {
        eye.z += moveZ;
      }
    }
    const inside = Math.abs(eye.x) < HALF - 0.08 && Math.abs(eye.z) < HALF - 0.08;
    const mapped = inside ? null : sampleMap(eye.x, eye.z);
    const foot = mapped == null ? floorTop : Math.max(floorTop, mapped);
    const ground = (sneaking ? foot + 1.32 : foot + 1.62);
    if (keys.has(" ") && onGround) {
      velocityY = 5.6;
      onGround = false;
    }
    if (!onGround) {
      velocityY -= 16 * dt;
      eye.y += velocityY * dt;
      if (eye.y <= ground) {
        eye.y = ground;
        velocityY = 0;
        onGround = true;
      }
    } else {
      eye.y = ground;
      velocityY = 0;
    }
  }

  function moveOrbit(dt) {
    const turn = 1.4 * dt;
    if (keys.has("arrowleft") || keys.has("a")) orbitYaw -= turn;
    if (keys.has("arrowright") || keys.has("d")) orbitYaw += turn;
    if (keys.has("arrowup") || keys.has("w")) orbitPitch = Math.min(1.35, orbitPitch + turn);
    if (keys.has("arrowdown") || keys.has("s")) orbitPitch = Math.max(-0.35, orbitPitch - turn);
  }

  function lookWithMouse(dx, dy) {
    yaw += dx * 0.0022;
    pitch -= dy * 0.0022;
    pitch = Math.max(-1.45, Math.min(1.45, pitch));
    frameDirty = true;
  }

  canvas.addEventListener("click", () => {
    canvas.focus();
    if (mode === "walk") canvas.requestPointerLock();
  });
  document.addEventListener("mousemove", (event) => {
    if (grab) {
      dragGrab(event);
      return;
    }
    if (mode === "walk" && document.pointerLockElement === canvas) {
      lookWithMouse(event.movementX, event.movementY);
      return;
    }
    if (!dragging) return;
    const dx = event.clientX - lastX;
    const dy = event.clientY - lastY;
    lastX = event.clientX;
    lastY = event.clientY;
    if (mode === "walk") lookWithMouse(dx, dy);
    else {
      orbitYaw += dx * 0.01;
      orbitPitch += dy * 0.01;
      orbitPitch = Math.max(-0.35, Math.min(1.35, orbitPitch));
    }
  });
  canvas.addEventListener("contextmenu", (event) => event.preventDefault());
  canvas.addEventListener("mousedown", (event) => {
    if (event.button === 2) {
      toggleDoor();
      return;
    }
    if (event.button === 0 && mode !== "walk" && (tool === "move" || tool === "wall") && beginGrab(event)) return;
    dragging = true;
    lastX = event.clientX;
    lastY = event.clientY;
  });
  let pressX = 0;
  let pressY = 0;
  canvas.addEventListener("mousedown", (event) => {
    pressX = event.clientX;
    pressY = event.clientY;
  });
  window.addEventListener("mouseup", (event) => {
    const moved = Math.hypot(event.clientX - pressX, event.clientY - pressY);
    if (grab) {
      endGrab();
      dragging = false;
      return;
    }
    dragging = false;
    if (event.button !== 0 || moved > 6 || mode === "walk") return;
    const rect = canvas.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) return;
    const ndcX = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    const ndcY = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    const ray = cameraRay(ndcX, ndcY);
    const hit = pick(ray.origin, ray.dir, 40);
    if (hit) activate(hit);
  });
  canvas.addEventListener("wheel", (event) => {
    orbitDist = Math.max(3, Math.min(40, orbitDist + Math.sign(event.deltaY) * 0.8));
    frameDirty = true;
  }, { passive: true });
  const heldKeys = new Set(["w", "a", "s", "d", "q", "e", "f", "arrowup", "arrowdown", "arrowleft", "arrowright", " "]);
  window.addEventListener("keydown", (event) => {
    const tag = document.activeElement && document.activeElement.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const key = event.key.toLowerCase();
    keys.add(key);
    if (key === "f" && !event.repeat) toggleDoor();
    if (key === "e" && !event.repeat && (mode === "walk" || document.activeElement === canvas)) useLook();
    if (heldKeys.has(key)) event.preventDefault();
  });
  window.addEventListener("keyup", (event) => keys.delete(event.key.toLowerCase()));

  function takeFiles(list) {
    [...list].forEach((file) => {
      const name = file.name || "";
      const picture = file.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp)$/i.test(name);
      const video = file.type.startsWith("video/") || /\.(mp4|webm|mov|m4v)$/i.test(name);
      if (picture || video) placeMedia(file);
    });
  }
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => {
    event.preventDefault();
    takeFiles(event.dataTransfer.files);
  });
  window.addEventListener("paste", (event) => {
    const files = [];
    [...event.clipboardData.items].forEach((item) => {
      if (item.kind === "file") {
        const file = item.getAsFile();
        if (file) files.push(file);
      }
    });
    takeFiles(files);
  });

  document.getElementById("walk").onclick = () => {
    mode = "walk";
    onGround = true;
    eye.y = standHeight;
    velocityY = 0;
    canvas.focus();
    canvas.requestPointerLock();
    status.textContent = "Walk is on. Mouse looks. W A S D moves. Space jumps. F opens a door. E uses whatever you are looking at.";
  };
  document.getElementById("orbit").onclick = () => {
    mode = "orbit";
    if (document.exitPointerLock) document.exitPointerLock();
    status.textContent = "Orbit is on. Drag the view to rotate. Arrows rotate it too.";
  };
  document.getElementById("slice").oninput = (event) => { clip = Number(event.target.value); frameDirty = true; };
  document.getElementById("cut").oninput = (event) => {
    cutPercent = Number(event.target.value);
    cutOn = true;
    document.getElementById("cuton").checked = true;
    applyCut();
    describeCut();
    frameDirty = true;
    batchDirty = true;
  };
  document.getElementById("cuton").onchange = (event) => {
    cutOn = event.target.checked;
    applyCut();
    describeCut();
    frameDirty = true;
    batchDirty = true;
  };
  document.getElementById("cutflip").onclick = () => {
    cutFlip = !cutFlip;
    document.getElementById("cutflip").className = cutFlip ? "current" : "";
    cutOn = true;
    document.getElementById("cuton").checked = true;
    applyCut();
    describeCut();
    frameDirty = true;
    batchDirty = true;
  };
  document.getElementById("cutx").onclick = () => setCutAxis(0);
  document.getElementById("cutz").onclick = () => setCutAxis(2);
  document.getElementById("cuty").onclick = () => setCutAxis(1);
  function useHouse(then) {
    const house = scenes.find((scene) => scene.house);
    if (house && activeScene !== house) showScene(house);
    then();
  }
  document.getElementById("newRender").onclick = () => {
    const scene = beginRender(`Render ${scenes.filter((item) => !item.house).length + 1}`);
    if (scene) showDetail("New render. This one stays separate. Add to it, or pick House to go back.");
  };
  document.getElementById("dollhouse").onclick = () => useHouse(() => frame(
    [0, 1.1, 0],
    7.4,
    1.12,
    Math.PI - 0.4,
    "Dollhouse view. The roof is open. Move the slider beside the model to cut into a wall and check the gaps.",
  ));
  document.getElementById("roomMain").onclick = () => useHouse(() => frame(
    [-0.6, 1.1, 0.3],
    3.4,
    0.85,
    0.8,
    "Kitchen, living, and office. Click the counter, the desk cord, or an outlet to read how it hooks up.",
  ));
  document.getElementById("roomBed").onclick = () => useHouse(() => frame(
    [1.05, 1.05, 0.65],
    2.6,
    0.8,
    2.4,
    "Bedroom. The outlet is on the east wall and the switch is beside the slider.",
  ));
  document.getElementById("roomBath").onclick = () => useHouse(() => frame(
    [1.0, 1.05, -0.7],
    2.5,
    0.75,
    2.2,
    "Bathroom. Shower, sink, and toilet each have their own water hookup. There is no tub.",
  ));
  function leader(mesh) {
    return (mesh.group && mesh.group[0]) || mesh;
  }

  function shiftMesh(mesh, dx, dy, dz) {
    if (!dx && !dy && !dz) return;
    const values = mesh.positions;
    for (let index = 0; index < values.length; index += 3) {
      values[index] += dx;
      values[index + 1] += dy;
      values[index + 2] += dz;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, values, gl.DYNAMIC_DRAW);
    measureMesh(mesh);
    (mesh.picks || []).forEach((item) => {
      item.min[0] += dx;
      item.min[1] += dy;
      item.min[2] += dz;
      item.max[0] += dx;
      item.max[1] += dy;
      item.max[2] += dz;
    });
    frameDirty = true;
  }

  function shiftGroup(mesh, dx, dy, dz) {
    (mesh.group || [mesh]).forEach((item) => shiftMesh(item, dx, dy, dz));
  }

  function groupBox(mesh) {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    (mesh.group || [mesh]).forEach((item) => {
      if (!item.bounds) return;
      for (let axis = 0; axis < 3; axis += 1) {
        if (item.bounds.min[axis] < min[axis]) min[axis] = item.bounds.min[axis];
        if (item.bounds.max[axis] > max[axis]) max[axis] = item.bounds.max[axis];
      }
    });
    return { min, max };
  }

  function hitsSolid(box, self) {
    const group = new Set(self.group || [self]);
    const gap = 0.003;
    for (let index = 0; index < objects.length; index += 1) {
      const other = objects[index];
      if (group.has(other) || other.lines || other.kind === "ground" || other.kind === "layer" || other.kind === "feeder" || other.alpha < 0.5 || !other.bounds) continue;
      if (self.kind === "solar" && (other.kind === "roof" || other.kind === "rafter")) continue;
      if (self.seat === "floor" && other.bounds.max[1] - other.bounds.min[1] < 0.05) continue;
      const bounds = other.bounds;
      if (box.min[0] < bounds.max[0] - gap && box.max[0] > bounds.min[0] + gap
        && box.min[1] < bounds.max[1] - gap && box.max[1] > bounds.min[1] + gap
        && box.min[2] < bounds.max[2] - gap && box.max[2] > bounds.min[2] + gap) return true;
    }
    return false;
  }

  function trySlide(mesh, dx, dz) {
    const box = groupBox(mesh);
    const moved = {
      min: [box.min[0] + dx, box.min[1], box.min[2] + dz],
      max: [box.max[0] + dx, box.max[1], box.max[2] + dz],
    };
    if (!hitsSolid(moved, mesh)) return [dx, dz];
    if (dx && !hitsSolid({
      min: [box.min[0] + dx, box.min[1], box.min[2]],
      max: [box.max[0] + dx, box.max[1], box.max[2]],
    }, mesh)) return [dx, 0];
    if (dz && !hitsSolid({
      min: [box.min[0], box.min[1], box.min[2] + dz],
      max: [box.max[0], box.max[1], box.max[2] + dz],
    }, mesh)) return [0, dz];
    return [0, 0];
  }

  function snapSeat(mesh) {
    const bottom = groupBox(mesh).min[1];
    const target = mesh.seat === "grade" ? 0 : mesh.seat === "floor" ? seatY : bottom;
    const dy = target - bottom;
    if (Math.abs(dy) > 0.0005) shiftGroup(mesh, 0, dy, 0);
  }

  function pointerRay(event) {
    const rect = canvas.getBoundingClientRect();
    const ndcX = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    const ndcY = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    return cameraRay(ndcX, ndcY);
  }

  function planePoint(origin, dir, y) {
    if (Math.abs(dir[1]) < 1e-5) return null;
    const t = (y - origin[1]) / dir[1];
    if (t < 0) return null;
    return [origin[0] + dir[0] * t, y, origin[2] + dir[2] * t];
  }

  function pickGrab(origin, dir) {
    let best = null;
    let bestT = 40;
    objects.forEach((mesh) => {
      if (!mesh.bounds || !layerVisible(mesh)) return;
      const lead = leader(mesh);
      if (tool === "wall" && lead.kind !== "wall") return;
      if (tool === "move" && !lead.item) return;
      const hit = rayAabb(origin, dir, mesh.bounds.min, mesh.bounds.max);
      if (hit != null && hit < bestT) {
        bestT = hit;
        best = lead;
      }
    });
    return best;
  }

  function beginGrab(event) {
    const ray = pointerRay(event);
    const mesh = pickGrab(ray.origin, ray.dir);
    if (!mesh) return false;
    const point = planePoint(ray.origin, ray.dir, groupBox(mesh).min[1]);
    if (!point) return false;
    (mesh.group || [mesh]).forEach((item) => {
      item.dynamic = true;
      item.batched = false;
    });
    grab = { mesh, last: point };
    batchDirty = true;
    frameDirty = true;
    showDetail(tool === "wall"
      ? `Dragging ${mesh.name}. It stops flush against the next wall.`
      : `Dragging ${mesh.name}. It stays flush with the floor and whatever it meets.`);
    return true;
  }

  function dragGrab(event) {
    const ray = pointerRay(event);
    const point = planePoint(ray.origin, ray.dir, grab.last[1]);
    if (!point) return;
    const slide = trySlide(grab.mesh, point[0] - grab.last[0], point[2] - grab.last[2]);
    grab.last = point;
    shiftGroup(grab.mesh, slide[0], 0, slide[1]);
    snapSeat(grab.mesh);
  }

  function endGrab() {
    const mesh = grab.mesh;
    snapSeat(mesh);
    (mesh.group || [mesh]).forEach((item) => { item.dynamic = false; });
    grab = null;
    batchDirty = true;
    frameDirty = true;
  }

  function setTool(name) {
    tool = name === "wall" || name === "move" ? name : "look";
    ["toolLook", "toolMove", "toolWall"].forEach((id) => {
      const button = document.getElementById(id);
      if (button) button.classList.toggle("current", button.dataset.tool === tool);
    });
    showDetail(tool === "wall"
      ? "Wall tool. Drag a wall. Other items stay put."
      : tool === "move"
        ? "Move tool. Drag furniture and placed items. Walls stay put unless you say so or use the wall tool."
        : "Look tool. Drag to orbit, or click a part to use it.");
  }

  function dropKind(kind) {
    for (let index = objects.length - 1; index >= 0; index -= 1) {
      const mesh = objects[index];
      if (mesh.kind !== kind) continue;
      releaseMesh(mesh);
      objects.splice(index, 1);
      (mesh.picks || []).forEach((item) => {
        const at = pickables.indexOf(item);
        if (at >= 0) pickables.splice(at, 1);
      });
    }
    batchDirty = true;
    frameDirty = true;
  }

  function ownGroup(meshes, seat) {
    meshes.forEach((mesh) => {
      mesh.group = meshes;
      mesh.item = true;
      mesh.seat = seat;
    });
  }

  function roofQuads(type) {
    const eave = HALF + 0.18;
    const low = 2.4;
    const high = 2.4 + 0.62;
    if (type === "shed") {
      return {
        south: [[-eave, low, -eave], [eave, low, -eave], [eave, high, eave], [-eave, high, eave]],
      };
    }
    if (type === "hip") {
      return {
        south: [[-eave, low, -eave], [eave, low, -eave], [0.55, high, 0], [-0.55, high, 0]],
        north: [[eave, low, eave], [-eave, low, eave], [-0.55, high, 0], [0.55, high, 0]],
        east: [[eave, low, -eave], [eave, low, eave], [0.55, high, 0]],
        west: [[-eave, low, eave], [-eave, low, -eave], [-0.55, high, 0]],
      };
    }
    return {
      south: [[-eave, low, -eave], [eave, low, -eave], [eave, high, 0], [-eave, high, 0]],
      north: [[-eave, low, eave], [eave, low, eave], [eave, high, 0], [-eave, high, 0]],
    };
  }

  function placeRoof(type) {
    const scene = activeScene;
    if (!scene) return;
    dropKind("roof");
    const mesh = new MeshBuilder();
    const quads = roofQuads(type);
    let normal = [0, 1, 0];
    Object.keys(quads).forEach((name) => {
      const found = mesh.slab(quads[name], 0.016, [0.45, 0.32, 0.24], `${type} ${name}`);
      if (name === "south") {
        normal = found;
        roofSouth = { quad: quads[name], normal: found };
      }
    });
    const built = mesh.finish("roof", `${type} roof`);
    ownGroup([built], "stay");
    showDetail(`${type} roof sits on the wall tops. Open rafters go under it, and solar sits on the south face.`);
    if (!normal) roofSouth = null;
  }

  function placeRafters(type) {
    if (!activeScene) return;
    dropKind("rafter");
    const mesh = new MeshBuilder();
    const wood = [0.55, 0.4, 0.26];
    const low = 2.48;
    const high = 2.92;
    const inner = HALF - 0.06;
    if (type === "king") {
      mesh.beam([-inner, low, 0], [inner, low, 0], 0.04, 0.09, wood, "chord");
      mesh.beam([0, low + 0.05, 0], [0, high, 0], 0.04, 0.09, wood, "king");
    }
    const count = 6;
    for (let index = 0; index < count; index += 1) {
      const x = -inner + ((inner * 2) * index) / (count - 1);
      if (type === "scissor") {
        mesh.beam([x - 0.02, low, -inner], [x + 0.02, high, inner], 0.035, 0.08, wood, "scissor");
        mesh.beam([x + 0.02, low, inner], [x - 0.02, high, -inner], 0.035, 0.08, wood, "scissor");
      } else if (type === "shed") {
        mesh.beam([x, low, -inner], [x, high, inner], 0.04, 0.1, wood, "rafter");
      } else {
        mesh.beam([x, low, -inner], [x, high, 0], 0.04, 0.1, wood, "rafter");
        mesh.beam([x, low, inner], [x, high, 0], 0.04, 0.1, wood, "rafter");
      }
    }
    const built = mesh.finish("rafter", `${type} rafters`);
    ownGroup([built], "stay");
    showDetail(`${type} rafters sit on the wall tops and stay open underneath. They do not run through the walls.`);
  }

  let stationPoint = null;
  function placePower(type) {
    if (!activeScene) return;
    const sizes = {
      battery: [0.46, 0.86, 0.55],
      inverter: [0.28, 0.62, 0.42],
      generator: [0.55, 0.58, 0.85],
      transfer: [0.1, 0.62, 0.36],
    };
    const size = sizes[type] || sizes.battery;
    let z = 0.15;
    objects.forEach((mesh) => {
      if (mesh.kind === "power" && mesh.bounds && mesh.bounds.max[2] + 0.25 > z) z = mesh.bounds.max[2] + size[2] * 0.5 + 0.12;
    });
    const x = -HALF - 0.04 - size[0] * 0.5;
    const y = size[1] * 0.5;
    const mesh = new MeshBuilder();
    const body = type === "generator" ? [0.28, 0.3, 0.26] : type === "inverter" ? [0.62, 0.64, 0.66] : [0.22, 0.24, 0.26];
    mesh.box([x, y, z], size, body, type);
    if (type === "battery") {
      mesh.box([x + size[0] * 0.2, y, z], [0.02, size[1] * 0.7, size[2] * 0.82], [0.35, 0.55, 0.38], "cell");
    } else if (type === "generator") {
      mesh.box([x, y + size[1] * 0.35, z], [size[0] * 0.4, 0.08, 0.16], [0.15, 0.15, 0.16], "vent");
    } else if (type === "transfer") {
      mesh.box([x + size[0] * 0.2, y, z], [0.01, 0.08, 0.08], [0.8, 0.2, 0.16], "switch");
    } else {
      mesh.box([x + size[0] * 0.35, y + 0.08, z], [0.01, 0.16, 0.2], [0.1, 0.35, 0.55], "display");
    }
    const built = mesh.finish("power", `${type} power station`);
    ownGroup([built], "grade");
    stationPoint = [x, size[1], z];
    showDetail(`${type} power station sits flush against the outside of the west wall. Solar cables land on it.`);
  }

  function placeSolar(type) {
    if (!activeScene) return;
    dropKind("solar");
    dropKind("feeder");
    const mesh = new MeshBuilder();
    let cableFrom = [0, 2.2, -HALF - 0.2];
    if (type !== "rack" && roofSouth) {
      const lifted = roofSouth.quad.map((point) => [
        point[0] + roofSouth.normal[0] * 0.02,
        point[1] + roofSouth.normal[1] * 0.02,
        point[2] + roofSouth.normal[2] * 0.02,
      ]);
      const center = [0, 0, 0];
      lifted.forEach((point) => { center[0] += point[0]; center[1] += point[1]; center[2] += point[2]; });
      center[0] /= lifted.length;
      center[1] /= lifted.length;
      center[2] /= lifted.length;
      const panel = lifted.map((point) => [
        point[0] + (center[0] - point[0]) * 0.22,
        point[1] + (center[1] - point[1]) * 0.22,
        point[2] + (center[2] - point[2]) * 0.22,
      ]);
      mesh.slab(panel, 0.012, [0.12, 0.16, 0.22], "panel");
      cableFrom = panel[0].slice();
    } else {
      const z0 = -HALF - 0.28;
      const z1 = -HALF - 1.5;
      mesh.slab([[-1.1, 0.7, z0], [1.1, 0.7, z0], [1.1, 1.35, z1], [-1.1, 1.35, z1]], 0.012, [0.12, 0.16, 0.22], "panel");
      mesh.box([-1.05, 0.35, z0], [0.04, 0.7, 0.04], [0.45, 0.46, 0.48], "post");
      mesh.box([1.05, 0.35, z0], [0.04, 0.7, 0.04], [0.45, 0.46, 0.48], "post");
      mesh.box([-1.05, 0.68, z1], [0.04, 1.36, 0.04], [0.45, 0.46, 0.48], "post");
      mesh.box([1.05, 0.68, z1], [0.04, 1.36, 0.04], [0.45, 0.46, 0.48], "post");
      cableFrom = [0, 0.7, z0];
    }
    const panels = mesh.finish("solar", "solar panels");
    const feed = new MeshBuilder();
    const land = stationPoint || [0, 0.4, -HALF - 0.08];
    const y = 0.28;
    const path = [cableFrom, [cableFrom[0], y, cableFrom[2]], [land[0], y, cableFrom[2]], [land[0], y, land[2]], [land[0], land[1], land[2]]];
    for (let index = 0; index < path.length - 1; index += 1) {
      segment(feed, path[index], path[index + 1], 0.012, [0.12, 0.12, 0.13], "solar cable");
    }
    feed.finish("feeder", "solar cable", 1, "electrical");
    ownGroup([panels], type === "rack" ? "grade" : "stay");
    showDetail(stationPoint
      ? "Solar panels are flush on the surface, and the cable runs to the power station."
      : "Solar panels are in. The cable ends at the south wall until you place a power station.");
  }

  function placePiece(name, center, size, color, kind) {
    const scene = activeScene;
    if (!scene || !canAddRender()) return;
    const edge = contentEdge(scene);
    const x = edge === -Infinity ? center[0] : edge + size[0] * 0.5 + 0.4;
    scene.drops += 1;
    const mesh = paintBox([x, center[1], center[2]], size, color, kind, "", name);
    if (kind !== "wall" && kind !== "footing" && kind !== "floor" && kind !== "layer") {
      mesh.item = true;
      mesh.seat = "floor";
    }
    showDetail(`${name} was added to ${scene.name}.`);
  }
  document.getElementById("wall").onclick = () => {
    placePiece("Wall", [0, 1.4, 0], [0.25, 2.8, 2.4], [0.7, 0.72, 0.76], "wall");
  };
  document.getElementById("beam").onclick = () => {
    placePiece("Beam", [0, 1.4, 0], [3.2, 0.25, 0.25], [0.72, 0.58, 0.32], "beam");
  };
  document.getElementById("footing").onclick = () => {
    placePiece("Footing", [0, 0.2, 0], [3, 0.4, 2], [0.35, 0.36, 0.38], "footing");
  };
  function applyTyped(raw) {
    const text = String(raw || "").replace(/\s+/g, " ").trim();
    if (!text) return;
    const lowered = text.toLowerCase().replace(/^(?:please\s+)?(?:add|put|place|use|grab)\s+/, "").replace(/^(?:a|an|the|this)\s+/, "");
    if (/\bwall tool\b/.test(lowered)) { setTool("wall"); return; }
    if (/\bmove tool\b/.test(lowered)) { setTool("move"); return; }
    if (/\blook tool\b/.test(lowered)) { setTool("look"); return; }
    if (lowered === "new render" || lowered === "new one") {
      const scene = beginRender(`Render ${scenes.filter((item) => !item.house).length + 1}`);
      if (scene) showDetail("New render. This one stays separate. Add to it, or pick House to go back.");
      return;
    }
    if (/\bsolar\b/.test(lowered)) {
      placeSolar(/\brack\b/.test(lowered) ? "rack" : "flush");
      return;
    }
    if (/\b(?:power station|battery|inverter|generator|transfer)\b/.test(lowered)) {
      const type = /\binverter\b/.test(lowered) ? "inverter" : /\bgenerator\b/.test(lowered) ? "generator" : /\btransfer\b/.test(lowered) ? "transfer" : "battery";
      placePower(type);
      return;
    }
    if (/\brafter\b/.test(lowered)) {
      const type = /\bking\b/.test(lowered) ? "king" : /\bscissor\b/.test(lowered) ? "scissor" : "common";
      placeRafters(type);
      return;
    }
    if (/\broof\b/.test(lowered)) {
      const type = /\bshed\b/.test(lowered) ? "shed" : /\bhip\b/.test(lowered) ? "hip" : "gable";
      placeRoof(type);
      return;
    }
    if (/\bwall\b/.test(lowered)) {
      placePiece("Wall", [0, 1.4, 0], [0.25, 2.8, 2.4], [0.7, 0.72, 0.76], "wall");
      return;
    }
    if (/\bbeam\b/.test(lowered)) {
      placePiece("Beam", [0, 1.4, 0], [3.2, 0.25, 0.25], [0.72, 0.58, 0.32], "beam");
      return;
    }
    if (/\bfooting\b/.test(lowered)) {
      placePiece("Footing", [0, 0.2, 0], [3, 0.4, 2], [0.35, 0.36, 0.38], "footing");
      return;
    }
    if (/\bdoor\b/.test(lowered)) {
      placePiece(text, [0, 1.05, 0], [0.9, 2.05, 0.08], [0.45, 0.48, 0.52], "door");
      return;
    }
    if (/\bwindow\b/.test(lowered)) {
      placePiece(text, [0, 1.4, 0], [1.1, 1.05, 0.08], [0.55, 0.72, 0.78], "window");
      return;
    }
    placePiece(text, [0, 0.6, 0], [0.8, 0.8, 0.8], [0.62, 0.48, 0.32], "piece");
  }
  let inboxReady = false;
  let inboxSeen = "";
  function pullInbox() {
    const script = document.createElement("script");
    script.src = "inbox.js?t=" + Date.now();
    script.onload = () => {
      const note = window.silvaInbox;
      script.remove();
      if (!note || !note.id) {
        inboxReady = true;
        return;
      }
      const fresh = typeof note.at === "number" && Date.now() - note.at < 15000;
      if (!inboxReady) {
        inboxReady = true;
        inboxSeen = note.id;
        if (!fresh) return;
      } else if (note.id === inboxSeen) {
        return;
      }
      inboxSeen = note.id;
      if (note.action === "new") {
        const scene = beginRender(`Render ${scenes.filter((item) => !item.house).length + 1}`);
        if (scene) showDetail("New render. This one stays separate. Add to it, or pick House to go back.");
        return;
      }
      if (note.action === "tool") {
        setTool(note.text);
        return;
      }
      if (note.action === "add" && note.text) applyTyped(note.text);
    };
    script.onerror = () => script.remove();
    document.body.appendChild(script);
  }
  setInterval(pullInbox, 1500);
  document.getElementById("export").onclick = () => {
    const blueprint = {
      structures: objects.filter((mesh) => mesh.meta).map((mesh) => mesh.meta),
    };
    const blob = new Blob([JSON.stringify(blueprint, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "silva-blueprint.json";
    link.click();
    status.textContent = `${activeScene ? activeScene.name : "This render"} saved as JSON.`;
  };

  const placeTypes = {
    roof: [["gable", "Gable"], ["shed", "Shed"], ["hip", "Hip"]],
    rafter: [["common", "Common"], ["king", "King post"], ["scissor", "Scissor"]],
    power: [["battery", "Battery bank"], ["inverter", "Inverter"], ["generator", "Generator"], ["transfer", "Transfer switch"]],
    solar: [["flush", "Flush on the roof"], ["rack", "Tilted rack"]],
  };
  function fillPlaceTypes() {
    const kind = document.getElementById("placeKind").value;
    const typeBox = document.getElementById("placeType");
    typeBox.innerHTML = "";
    placeTypes[kind].forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      typeBox.appendChild(option);
    });
  }
  document.getElementById("placeKind").onchange = fillPlaceTypes;
  document.getElementById("toolLook").onclick = () => setTool("look");
  document.getElementById("toolMove").onclick = () => setTool("move");
  document.getElementById("toolWall").onclick = () => setTool("wall");
  document.getElementById("placeGo").onclick = () => {
    const kind = document.getElementById("placeKind").value;
    const picked = document.getElementById("placeType").value;
    if (kind === "roof") placeRoof(picked);
    else if (kind === "rafter") placeRafters(picked);
    else if (kind === "power") placePower(picked);
    else placeSolar(picked);
  };
  fillPlaceTypes();
  Object.keys(layerOn).forEach((id) => {
    const box = document.getElementById(id);
    if (!box) return;
    layerOn[id] = box.checked;
    box.addEventListener("change", () => {
      layerOn[id] = box.checked;
      frameDirty = true;
    });
  });

  placeDefaults();
  adoptHouse();
  status.textContent = "Hit Walk and click the view. E uses the part you look at. The slider beside the model cuts into the walls.";
  requestAnimationFrame(draw);
})();
