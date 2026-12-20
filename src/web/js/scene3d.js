/* global THREE */

class NetworkScene3D {
  constructor(container, labelsOverlay, onSelectRouter) {
    this.container = container;
    this.labelsOverlay = labelsOverlay;
    this.onSelectRouter = onSelectRouter;

    this.scene = new THREE.Scene();
    this.scene.fog = new THREE.FogExp2(0x060b16, 0.015);

    const w = container.clientWidth || 800;
    const h = container.clientHeight || 500;
    this.camera = new THREE.PerspectiveCamera(44, w / h, 0.1, 140);
    this.camera.position.set(0, 13.5, 22.5);

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.shadowMap.enabled = false;
    container.appendChild(this.renderer.domElement);

    this.controls = new THREE.OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.maxPolarAngle = Math.PI * 0.48;
    this.controls.minDistance = 5;
    this.controls.maxDistance = 36;
    this.controls.target.set(0, 0.8, 0);

    // Camera transition state
    this.camTransition = null;

    // Shared materials and geometries
    this.colors = {
      HIGH: 0x00e5ff,
      MEDIUM: 0xffb703,
      LOW: 0xa855f7,
      DROP: 0xef4444,
      IDLE: 0x334155,
    };

    this.packetGeo = {
      HIGH: new THREE.BoxGeometry(0.26, 0.18, 0.18),
      MEDIUM: new THREE.BoxGeometry(0.34, 0.22, 0.22),
      LOW: new THREE.BoxGeometry(0.44, 0.26, 0.26),
    };
    this.queueSlotGeo = new THREE.BoxGeometry(0.16, 0.24, 0.24);
    this.packetMat = {
      HIGH: new THREE.MeshStandardMaterial({
        color: this.colors.HIGH,
        emissive: 0x0099bb,
        emissiveIntensity: 0.9,
        roughness: 0.25,
        metalness: 0.35,
      }),
      MEDIUM: new THREE.MeshStandardMaterial({
        color: this.colors.MEDIUM,
        emissive: 0xb46900,
        emissiveIntensity: 0.85,
        roughness: 0.25,
        metalness: 0.35,
      }),
      LOW: new THREE.MeshStandardMaterial({
        color: this.colors.LOW,
        emissive: 0x6b21a8,
        emissiveIntensity: 0.85,
        roughness: 0.25,
        metalness: 0.35,
      }),
    };

    this.nodePositions = {};
    this.nodeVisuals = {};
    this.routerVisuals = {};
    this.linkCurves = {};
    this.linkMeshes = {};
    this.labelElements = {};
    this.clickableMeshes = [];

    this.activeFlights = [];
    this.dropParticles = [];
    this.selectedRouter = "R3";
    this.latestState = null;

    this.renderSimTime = 0;
    this.targetSimTime = 0;
    this.simSpeed = 0.2;
    this.simRunning = true;

    this._setupLightingAndEnvironment();
    this._setupInteraction();
    this._lastFrameMs = performance.now();
    this._animate = this._animate.bind(this);
    requestAnimationFrame(this._animate);
  }

  _setupLightingAndEnvironment() {
    const ambient = new THREE.AmbientLight(0x8bb4f8, 0.85);
    this.scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xe0f2fe, 1.35);
    keyLight.position.set(10, 18, 12);
    this.scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x818cf8, 0.65);
    rimLight.position.set(-14, 10, -10);
    this.scene.add(rimLight);

    // Sleek cyber grid floor
    const grid = new THREE.GridHelper(42, 42, 0x1e3a5f, 0x0f1f38);
    grid.position.y = -0.02;
    this.scene.add(grid);

    const floorGeo = new THREE.PlaneGeometry(42, 30);
    const floorMat = new THREE.MeshBasicMaterial({
      color: 0x050a14,
      transparent: true,
      opacity: 0.72,
    });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.04;
    this.scene.add(floor);
  }

  _setupInteraction() {
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    const dom = this.renderer.domElement;

    dom.addEventListener("pointerdown", (e) => {
      this._downPos = { x: e.clientX, y: e.clientY };
    });

    dom.addEventListener("pointerup", (e) => {
      if (!this._downPos) return;
      const dx = e.clientX - this._downPos.x;
      const dy = e.clientY - this._downPos.y;
      if (dx * dx + dy * dy > 25) return; // ignore drags

      const rect = dom.getBoundingClientRect();
      this.pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      this.pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      this.raycaster.setFromCamera(this.pointer, this.camera);
      const hits = this.raycaster.intersectObjects(this.clickableMeshes, false);
      if (hits.length > 0 && hits[0].object.userData.routerId) {
        const rid = hits[0].object.userData.routerId;
        this.selectRouter(rid);
        if (this.onSelectRouter) this.onSelectRouter(rid);
      }
    });

    window.addEventListener("resize", () => this.resize());
  }

  resize() {
    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    if (!w || !h) return;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  buildTopology(topology) {
    // Clear existing if rebuilt
    for (const n of topology.nodes) {
      const vec = new THREE.Vector3(n.pos[0], n.pos[1], n.pos[2]);
      this.nodePositions[n.id] = vec;
      if (n.kind === "router") {
        this._buildRouter(n, vec);
      } else {
        this._buildEndpoint(n, vec);
      }
      this._createNodeLabel(n);
    }

    for (const link of topology.links) {
      this._buildLink(link);
    }

    this.selectRouter(this.selectedRouter);
  }

  _buildEndpoint(node, pos) {
    const group = new THREE.Group();
    group.position.copy(pos);

    const clsColor = this.colors[node.class] || 0x38bdf8;
    const isSource = node.kind === "source";

    const baseGeo = new THREE.CylinderGeometry(0.65, 0.78, 0.25, 24);
    const baseMat = new THREE.MeshStandardMaterial({
      color: 0x16223b,
      metalness: 0.6,
      roughness: 0.35,
    });
    const base = new THREE.Mesh(baseGeo, baseMat);
    base.position.y = 0.12;
    group.add(base);

    const towerGeo = isSource
      ? new THREE.CylinderGeometry(0.28, 0.36, 1.05, 8)
      : new THREE.BoxGeometry(0.75, 0.85, 0.75);
    const towerMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      metalness: 0.5,
      roughness: 0.3,
    });
    const tower = new THREE.Mesh(towerGeo, towerMat);
    tower.position.y = 0.72;
    group.add(tower);

    const beaconGeo = new THREE.OctahedronGeometry(0.22, 0);
    const beaconMat = new THREE.MeshStandardMaterial({
      color: clsColor,
      emissive: clsColor,
      emissiveIntensity: 0.9,
    });
    const beacon = new THREE.Mesh(beaconGeo, beaconMat);
    beacon.position.y = 1.48;
    group.add(beacon);

    const ringGeo = new THREE.RingGeometry(0.78, 0.9, 32);
    const ringMat = new THREE.MeshBasicMaterial({
      color: clsColor,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.45,
    });
    const ring = new THREE.Mesh(ringGeo, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.02;
    group.add(ring);

    this.scene.add(group);
    this.nodeVisuals[node.id] = { group, beacon, ring };
  }

  _buildRouter(node, pos) {
    const group = new THREE.Group();
    group.position.copy(pos);

    const isCore = Boolean(node.is_bottleneck);
    const w = isCore ? 2.4 : 1.95;
    const h = isCore ? 0.82 : 0.68;
    const d = isCore ? 1.95 : 1.65;

    const bodyGeo = new THREE.BoxGeometry(w, h, d);
    const bodyMat = new THREE.MeshStandardMaterial({
      color: isCore ? 0x1e2c4a : 0x16233d,
      metalness: 0.65,
      roughness: 0.28,
    });
    const body = new THREE.Mesh(bodyGeo, bodyMat);
    body.position.y = h / 2 + 0.06;
    body.userData.routerId = node.id;
    this.clickableMeshes.push(body);
    group.add(body);

    // Top metallic strip
    const topGeo = new THREE.BoxGeometry(w * 0.88, 0.08, d * 0.88);
    const topMat = new THREE.MeshStandardMaterial({
      color: isCore ? 0x2a3f66 : 0x223557,
      metalness: 0.7,
      roughness: 0.2,
    });
    const topPlate = new THREE.Mesh(topGeo, topMat);
    topPlate.position.y = h + 0.08;
    topPlate.userData.routerId = node.id;
    this.clickableMeshes.push(topPlate);
    group.add(topPlate);

    // Corner antennas
    const antGeo = new THREE.CylinderGeometry(0.03, 0.04, isCore ? 0.72 : 0.52, 8);
    const antMat = new THREE.MeshStandardMaterial({ color: 0x64748b, metalness: 0.8 });
    const offsets = isCore
      ? [
          [-w * 0.38, -d * 0.38],
          [-w * 0.38, d * 0.38],
          [w * 0.38, -d * 0.38],
          [w * 0.38, d * 0.38],
        ]
      : [
          [-w * 0.36, -d * 0.36],
          [-w * 0.36, d * 0.36],
        ];
    for (const [ax, az] of offsets) {
      const ant = new THREE.Mesh(antGeo, antMat);
      ant.position.set(ax, h + 0.32, az);
      group.add(ant);
    }

    // Utilization glow ring around base
    const utilGeo = new THREE.RingGeometry(w * 0.62, w * 0.74, 40);
    const utilMat = new THREE.MeshBasicMaterial({
      color: 0x10b981,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.7,
    });
    const utilRing = new THREE.Mesh(utilGeo, utilMat);
    utilRing.rotation.x = -Math.PI / 2;
    utilRing.position.y = 0.02;
    group.add(utilRing);

    // Selection ring
    const selGeo = new THREE.RingGeometry(w * 0.8, w * 0.88, 48);
    const selMat = new THREE.MeshBasicMaterial({
      color: 0x00e5ff,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.0,
    });
    const selRing = new THREE.Mesh(selGeo, selMat);
    selRing.rotation.x = -Math.PI / 2;
    selRing.position.y = 0.03;
    group.add(selRing);

    // Egress transmitter ring on +X face
    const txGeo = new THREE.TorusGeometry(0.24, 0.055, 10, 24);
    const txMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      emissive: 0x0f172a,
      emissiveIntensity: 0.9,
    });
    const txRing = new THREE.Mesh(txGeo, txMat);
    txRing.rotation.y = Math.PI / 2;
    txRing.position.set(w / 2 + 0.14, h * 0.65, 0);
    group.add(txRing);

    // Floating 3D Queue Rack Group above router
    const rackGroup = new THREE.Group();
    rackGroup.position.set(0, h + 0.78, 0);
    group.add(rackGroup);

    // Build FIFO tray (1 wide lane) & Multi-Class tray (3 parallel lanes)
    const fifoGroup = this._createQueueTrayGroup(1, isCore);
    const classGroup = this._createQueueTrayGroup(3, isCore);
    classGroup.visible = false;
    rackGroup.add(fifoGroup);
    rackGroup.add(classGroup);

    this.scene.add(group);
    this.routerVisuals[node.id] = {
      group,
      body,
      utilRing,
      selRing,
      txRing,
      rackGroup,
      fifoGroup,
      classGroup,
      fifoSlots: [],
      classSlots: { HIGH: [], MEDIUM: [], LOW: [] },
      isCore,
    };
  }

  _createQueueTrayGroup(lanes, isCore) {
    const g = new THREE.Group();
    const trayLen = isCore ? 3.2 : 2.6;
    if (lanes === 1) {
      const trayGeo = new THREE.BoxGeometry(trayLen, 0.07, 0.95);
      const trayMat = new THREE.MeshStandardMaterial({
        color: 0x0f1f3a,
        transparent: true,
        opacity: 0.72,
        roughness: 0.3,
      });
      const tray = new THREE.Mesh(trayGeo, trayMat);
      g.add(tray);

      const borderGeo = new THREE.BoxGeometry(trayLen + 0.04, 0.04, 0.04);
      const borderMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
      const b1 = new THREE.Mesh(borderGeo, borderMat);
      b1.position.set(0, 0.04, -0.47);
      const b2 = b1.clone();
      b2.position.set(0, 0.04, 0.47);
      g.add(b1, b2);
    } else {
      const laneOffsets = [
        { cls: "HIGH", z: -0.62, color: this.colors.HIGH },
        { cls: "MEDIUM", z: 0.0, color: this.colors.MEDIUM },
        { cls: "LOW", z: 0.62, color: this.colors.LOW },
      ];
      for (const lane of laneOffsets) {
        const trayGeo = new THREE.BoxGeometry(trayLen, 0.06, 0.44);
        const trayMat = new THREE.MeshStandardMaterial({
          color: 0x0f1f3a,
          transparent: true,
          opacity: 0.75,
        });
        const tray = new THREE.Mesh(trayGeo, trayMat);
        tray.position.z = lane.z;
        g.add(tray);

        const railGeo = new THREE.BoxGeometry(trayLen + 0.04, 0.035, 0.035);
        const railMat = new THREE.MeshBasicMaterial({ color: lane.color });
        const rail = new THREE.Mesh(railGeo, railMat);
        rail.position.set(0, 0.03, lane.z + 0.22);
        g.add(rail);
      }
    }
    return g;
  }

  _buildLink(link) {
    const p1 = this.nodePositions[link.src].clone().add(new THREE.Vector3(0, 0.42, 0));
    const p2 = this.nodePositions[link.dst].clone().add(new THREE.Vector3(0, 0.42, 0));
    const mid = p1.clone().add(p2).multiplyScalar(0.5);
    mid.y += link.is_bottleneck ? 0.55 : 0.28;

    const curve = new THREE.QuadraticBezierCurve3(p1, mid, p2);
    this.linkCurves[`${link.src}->${link.dst}`] = curve;

    const radius = link.is_bottleneck ? 0.095 : 0.045;
    const tubeGeo = new THREE.TubeGeometry(curve, 24, radius, 10, false);
    const tubeMat = new THREE.MeshStandardMaterial({
      color: link.is_bottleneck ? 0xf59e0b : 0x2563eb,
      emissive: link.is_bottleneck ? 0xb45309 : 0x1d4ed8,
      emissiveIntensity: link.is_bottleneck ? 0.65 : 0.38,
      transparent: true,
      opacity: link.is_bottleneck ? 0.85 : 0.58,
    });
    const tube = new THREE.Mesh(tubeGeo, tubeMat);
    this.scene.add(tube);
    this.linkMeshes[`${link.src}->${link.dst}`] = tube;
  }

  _createNodeLabel(node) {
    const el = document.createElement("div");
    el.className = "node-label" + (node.is_bottleneck ? " bottleneck" : "");
    el.innerHTML = `<div><strong>${node.id}</strong> ${node.label.split("·")[1] || ""}</div><div class="lbl-sub"></div>`;
    this.labelsOverlay.appendChild(el);
    this.labelElements[node.id] = { el, sub: el.querySelector(".lbl-sub"), node };
  }

  selectRouter(routerId) {
    this.selectedRouter = routerId;
    for (const [id, rv] of Object.entries(this.routerVisuals)) {
      rv.selRing.material.opacity = id === routerId ? 0.92 : 0.0;
    }
  }

  setCameraPreset(preset) {
    const presets = {
      overview: { pos: new THREE.Vector3(0, 13.5, 22.5), target: new THREE.Vector3(0, 0.6, 0) },
      core: { pos: new THREE.Vector3(-2.4, 4.8, 7.8), target: new THREE.Vector3(0.4, 1.3, 0) },
      queues: { pos: new THREE.Vector3(-3.8, 4.2, 11.0), target: new THREE.Vector3(-2.2, 1.6, 0) },
      top: { pos: new THREE.Vector3(0, 24.5, 0.5), target: new THREE.Vector3(0, 0, 0) },
    };
    if (presets[preset]) {
      this.camTransition = {
        pos: presets[preset].pos.clone(),
        target: presets[preset].target.clone(),
      };
    }
  }

  ingestFrame(frame) {
    // Detect simulation reset (time jumped backward)
    if (frame.sim_time < this.targetSimTime - 0.1) {
      for (const f of this.activeFlights) this.scene.remove(f.mesh);
      this.activeFlights = [];
      for (const p of this.dropParticles) {
        this.scene.remove(p.mesh);
        p.mesh.geometry.dispose();
        p.mesh.material.dispose();
      }
      this.dropParticles = [];
      this.renderSimTime = frame.sim_time;
    }

    this.latestState = frame;
    this.simRunning = frame.running;
    this.simSpeed = frame.speed_multiplier || 0.2;
    this.targetSimTime = frame.sim_time;

    if (Math.abs(this.renderSimTime - this.targetSimTime) > 0.4) {
      this.renderSimTime = this.targetSimTime;
    }

    // Update router 3D queues and utilization colors
    const routers = frame.routers || {};
    for (const [rid, rState] of Object.entries(routers)) {
      const rv = this.routerVisuals[rid];
      if (!rv) continue;
      this._syncRouterQueues(rv, rState);
    }

    // Spawn moving packets and drop bursts from SimPy events
    if (Array.isArray(frame.events)) {
      for (const ev of frame.events) {
        if (ev.kind === "link_flight") {
          this._spawnFlight(ev.src, ev.dst, ev.traffic_class, ev.time, ev.duration);
        } else if (ev.kind === "tx_start") {
          const total = Math.max(0.015, (ev.tx_duration || 0) + (ev.propagation_sec || 0));
          this._spawnFlight(ev.router, ev.next_hop, ev.traffic_class, ev.time, total);
        } else if (ev.kind === "drop") {
          this._spawnDropBurst(ev.router);
        }
      }
    }
  }

  _syncRouterQueues(rv, rState) {
    const isFifo = rState.scheduler === "FIFO";
    rv.fifoGroup.visible = isFifo;
    rv.classGroup.visible = !isFifo;

    const loadRatio = rState.capacity > 0 ? rState.total_queued / rState.capacity : 0;
    const utilColor =
      loadRatio > 0.72 ? 0xef4444 : loadRatio > 0.35 ? 0xf59e0b : 0x10b981;
    rv.utilRing.material.color.setHex(utilColor);

    // Update active egress transmitter ring
    if (rState.transmitting) {
      const c = this.colors[rState.transmitting.cls] || 0x38bdf8;
      rv.txRing.material.color.setHex(c);
      rv.txRing.material.emissive.setHex(c);
      rv.txRing.material.emissiveIntensity = 1.4;
    } else {
      rv.txRing.material.color.setHex(0x334155);
      rv.txRing.material.emissive.setHex(0x0f172a);
      rv.txRing.material.emissiveIntensity = 0.5;
    }

    const trayLen = rv.isCore ? 3.0 : 2.4;

    if (isFifo) {
      // Clear old slots
      for (const m of rv.fifoSlots) rv.fifoGroup.remove(m);
      rv.fifoSlots = [];

      const items = (rState.queued_packets || []).slice(0, 16);
      const step = trayLen / 16;
      const startX = trayLen * 0.45;
      items.forEach((item, idx) => {
        const mesh = new THREE.Mesh(this.queueSlotGeo, this.packetMat[item.cls]);
        const row = idx % 2 === 0 ? -0.18 : 0.18;
        const col = Math.floor(idx / 2);
        mesh.position.set(startX - col * (step * 1.9), 0.18, row);
        rv.fifoGroup.add(mesh);
        rv.fifoSlots.push(mesh);
      });
    } else {
      const laneZ = { HIGH: -0.62, MEDIUM: 0.0, LOW: 0.62 };
      for (const cls of ["HIGH", "MEDIUM", "LOW"]) {
        for (const m of rv.classSlots[cls]) rv.classGroup.remove(m);
        rv.classSlots[cls] = [];

        const items = (rState.class_queues?.[cls] || []).slice(0, 12);
        const step = trayLen / 12;
        const startX = trayLen * 0.45;
        items.forEach((_item, idx) => {
          const mesh = new THREE.Mesh(this.queueSlotGeo, this.packetMat[cls]);
          mesh.position.set(startX - idx * step, 0.17, laneZ[cls]);
          rv.classGroup.add(mesh);
          rv.classSlots[cls].push(mesh);
        });
      }
    }
  }

  _spawnFlight(src, dst, trafficClass, startTime, duration) {
    const key = `${src}->${dst}`;
    const curve = this.linkCurves[key];
    if (!curve || this.activeFlights.length > 260) return;

    const geo = this.packetGeo[trafficClass] || this.packetGeo.HIGH;
    const mat = this.packetMat[trafficClass] || this.packetMat.HIGH;
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.copy(curve.getPointAt(0));
    this.scene.add(mesh);

    this.activeFlights.push({
      mesh,
      curve,
      startTime,
      duration: Math.max(0.025, duration),
    });
  }

  _spawnDropBurst(routerId) {
    const rv = this.routerVisuals[routerId];
    if (!rv || this.dropParticles.length > 80) return;
    const origin = rv.group.position.clone().add(new THREE.Vector3(0, 1.95, 0));

    for (let i = 0; i < 6; i++) {
      const geo = new THREE.SphereGeometry(0.08, 6, 6);
      const mat = new THREE.MeshBasicMaterial({
        color: 0xef4444,
        transparent: true,
        opacity: 1.0,
      });
      const spark = new THREE.Mesh(geo, mat);
      spark.position.copy(origin);
      this.scene.add(spark);
      this.dropParticles.push({
        mesh: spark,
        vel: new THREE.Vector3(
          (Math.random() - 0.5) * 2.2,
          1.4 + Math.random() * 1.8,
          (Math.random() - 0.5) * 2.2
        ),
        life: 0.55,
        maxLife: 0.55,
      });
    }
  }

  _updateLabels() {
    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    if (!w || !h) return;

    const routers = this.latestState?.routers || {};

    for (const [id, entry] of Object.entries(this.labelElements)) {
      const basePos = this.nodePositions[id];
      if (!basePos) continue;
      const worldPos = basePos
        .clone()
        .add(new THREE.Vector3(0, entry.node.kind === "router" ? 2.45 : 1.95, 0));
      const projected = worldPos.project(this.camera);

      if (projected.z > 1) {
        entry.el.style.display = "none";
        continue;
      }
      entry.el.style.display = "block";
      const x = (projected.x * 0.5 + 0.5) * w;
      const y = (-projected.y * 0.5 + 0.5) * h;
      entry.el.style.left = `${x}px`;
      entry.el.style.top = `${y}px`;

      if (entry.node.kind === "router" && routers[id]) {
        const rs = routers[id];
        const dropTotal =
          (rs.dropped?.HIGH || 0) + (rs.dropped?.MEDIUM || 0) + (rs.dropped?.LOW || 0);
        entry.sub.textContent = `Q: ${rs.total_queued}/${rs.capacity}${
          dropTotal > 0 ? ` · Drop:${dropTotal}` : ""
        }`;
      } else if (entry.node.kind === "source" && this.latestState?.config) {
        const cls = entry.node.class;
        const rate = this.latestState.config.arrival_rates?.[cls] ?? 0;
        entry.sub.textContent = `λ = ${rate} pkt/s`;
      } else if (entry.node.kind === "sink" && this.latestState?.metrics) {
        const cls = entry.node.class;
        const cm = this.latestState.metrics.classes?.[cls];
        entry.sub.textContent = cm ? `${cm.delivered} rx · ${cm.avg_wait_ms} ms` : "";
      }
    }
  }

  _animate(nowMs) {
    requestAnimationFrame(this._animate);
    const dtWall = Math.min(0.05, (nowMs - this._lastFrameMs) / 1000);
    this._lastFrameMs = nowMs;

    if (this.simRunning) {
      this.renderSimTime += dtWall * this.simSpeed;
      const drift = this.targetSimTime - this.renderSimTime;
      this.renderSimTime += drift * 0.25;
    }

    // Smooth camera preset transition
    if (this.camTransition) {
      this.camera.position.lerp(this.camTransition.pos, 0.12);
      this.controls.target.lerp(this.camTransition.target, 0.12);
      if (this.camera.position.distanceTo(this.camTransition.pos) < 0.08) {
        this.camTransition = null;
      }
    }

    // Rotate source/sink beacon crystals gently
    for (const nv of Object.values(this.nodeVisuals)) {
      nv.beacon.rotation.y += dtWall * 1.4;
    }

    // Advance packets in flight along fiber curves
    for (let i = this.activeFlights.length - 1; i >= 0; i--) {
      const f = this.activeFlights[i];
      const u = (this.renderSimTime - f.startTime) / f.duration;
      if (u >= 1.0) {
        this.scene.remove(f.mesh);
        this.activeFlights.splice(i, 1);
      } else if (u >= 0.0) {
        const pt = f.curve.getPointAt(u);
        const tangent = f.curve.getTangentAt(u);
        f.mesh.position.copy(pt);
        f.mesh.lookAt(pt.clone().add(tangent));
      }
    }

    // Update red drop sparks
    for (let i = this.dropParticles.length - 1; i >= 0; i--) {
      const p = this.dropParticles[i];
      p.life -= dtWall;
      if (p.life <= 0) {
        this.scene.remove(p.mesh);
        p.mesh.geometry.dispose();
        p.mesh.material.dispose();
        this.dropParticles.splice(i, 1);
      } else {
        p.mesh.position.addScaledVector(p.vel, dtWall);
        p.vel.y -= 3.2 * dtWall;
        p.mesh.material.opacity = p.life / p.maxLife;
      }
    }

    this.controls.update();
    this.renderer.render(this.scene, this.camera);
    this._updateLabels();
  }
}
window.NetworkScene3D = NetworkScene3D;
