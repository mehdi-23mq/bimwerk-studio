import {
  Home,
  LoaderCircle,
  Move,
  PanelRight,
  Rotate3D,
  Scan,
  Square,
} from "lucide-react";
import {
  AmbientLight,
  BufferAttribute,
  BufferGeometry,
  Color,
  DirectionalLight,
  DoubleSide,
  GridHelper,
  Group,
  Mesh,
  MeshStandardMaterial,
  MOUSE,
  PerspectiveCamera,
  PCFSoftShadowMap,
  Raycaster,
  SRGBColorSpace,
  Scene,
  Vector2,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { getGeometry } from "../api";
import type { ModelGeometry, ModelInfo } from "../types";

type NavigationMode = "orbit" | "pan";
type ViewPreset = "home" | "top" | "front" | "side";

interface ViewerProps {
  models: ModelInfo[];
  selectedKey: string | null;
  showGrid: boolean;
  revision: string;
  onSelect: (key: string | null) => void;
}

interface RenderedElementMesh extends Mesh<BufferGeometry, MeshStandardMaterial> {
  userData: {
    modelId: string;
    faceElementIds: number[];
    baseColors: Float32Array;
    colorSize: 3 | 4;
  };
}

function parseColor(value: string): { color: Color; opacity: number } {
  const hex = value.startsWith("#") ? value : "#c5c9cc";
  if (hex.length === 7) return { color: new Color(hex), opacity: 1 };
  const rgb = value.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
  if (rgb) {
    return {
      color: new Color(
        Number(rgb[1]) / 255,
        Number(rgb[2]) / 255,
        Number(rgb[3]) / 255,
      ),
      opacity: rgb[4] === undefined ? 1 : Math.max(0, Math.min(1, Number(rgb[4]))),
    };
  }
  return { color: new Color("#c5c9cc"), opacity: 1 };
}

function disposeRoot(root: Group) {
  root.traverse((object) => {
    if (object instanceof Mesh) {
      object.geometry.dispose();
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      materials.forEach((material) => material.dispose());
    }
  });
  root.clear();
}

export default function IfcViewer({
  models,
  selectedKey,
  showGrid,
  revision,
  onSelect,
}: ViewerProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<Scene | null>(null);
  const cameraRef = useRef<PerspectiveCamera | null>(null);
  const rendererRef = useRef<WebGLRenderer | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const modelRootRef = useRef<Group | null>(null);
  const gridRef = useRef<GridHelper | null>(null);
  const meshListRef = useRef<RenderedElementMesh[]>([]);
  const fittedRevisionRef = useRef<string | null>(null);
  const fitDistanceRef = useRef(30);
  const [mode, setMode] = useState<NavigationMode>("orbit");
  const [geometries, setGeometries] = useState<Record<string, ModelGeometry>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const modelIdsKey = useMemo(() => models.map((model) => model.id).join("|"), [models]);
  const hasGeometry = Object.values(geometries).some((geometry) => geometry.indices.length > 0);
  const geometryFailure = models.find((model) => model.geometryError)?.geometryError;

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ antialias: true, alpha: true });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "WebGL ist in diesem Browser nicht verfügbar.");
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x111a23, 0);
    renderer.outputColorSpace = SRGBColorSpace;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = PCFSoftShadowMap;

    const scene = new Scene();
    const camera = new PerspectiveCamera(42, 1, 0.01, 1000000);
    camera.up.set(0, 1, 0);
    camera.position.set(35, 28, 35);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.1;
    controls.maxDistance = 100000;
    controls.target.set(0, 0, 0);
    controls.mouseButtons = {
      LEFT: MOUSE.ROTATE,
      MIDDLE: MOUSE.DOLLY,
      RIGHT: MOUSE.PAN,
    };

    scene.add(new AmbientLight(0xffffff, 1.7));
    const keyLight = new DirectionalLight(0xfff5e8, 2.1);
    keyLight.position.set(30, 50, 25);
    keyLight.castShadow = true;
    scene.add(keyLight);
    const fillLight = new DirectionalLight(0x9bc8f5, 0.8);
    fillLight.position.set(-25, 20, -30);
    scene.add(fillLight);

    const modelRoot = new Group();
    scene.add(modelRoot);
    mount.appendChild(renderer.domElement);
    sceneRef.current = scene;
    cameraRef.current = camera;
    rendererRef.current = renderer;
    controlsRef.current = controls;
    modelRootRef.current = modelRoot;

    const resize = () => {
      const width = Math.max(1, mount.clientWidth);
      const height = Math.max(1, mount.clientHeight);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    resize();

    renderer.setAnimationLoop(() => {
      controls.update();
      renderer.render(scene, camera);
    });

    let pointerStart: { x: number; y: number } | null = null;
    const raycaster = new Raycaster();
    const pointer = new Vector2();
    const rememberPointer = (event: PointerEvent) => {
      pointerStart = { x: event.clientX, y: event.clientY };
    };
    const pickElement = (event: MouseEvent) => {
      if (pointerStart && Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 5) {
        pointerStart = null;
        return;
      }
      pointerStart = null;
      const bounds = renderer.domElement.getBoundingClientRect();
      pointer.set(
        ((event.clientX - bounds.left) / bounds.width) * 2 - 1,
        -((event.clientY - bounds.top) / bounds.height) * 2 + 1,
      );
      raycaster.setFromCamera(pointer, camera);
      const intersection = raycaster.intersectObjects(meshListRef.current, false)[0];
      const faceIndex = intersection?.faceIndex;
      const mesh = intersection?.object as RenderedElementMesh | undefined;
      const elementId = faceIndex === undefined || faceIndex === null
        ? undefined
        : mesh?.userData.faceElementIds[faceIndex];
      if (mesh && elementId !== undefined) {
        onSelect(`${mesh.userData.modelId}:${elementId}`);
      } else {
        onSelect(null);
      }
    };
    renderer.domElement.addEventListener("pointerdown", rememberPointer);
    renderer.domElement.addEventListener("click", pickElement);

    return () => {
      observer.disconnect();
      renderer.domElement.removeEventListener("pointerdown", rememberPointer);
      renderer.domElement.removeEventListener("click", pickElement);
      renderer.setAnimationLoop(null);
      controls.dispose();
      if (modelRootRef.current) disposeRoot(modelRootRef.current);
      gridRef.current?.geometry.dispose();
      if (gridRef.current) {
        const materials = Array.isArray(gridRef.current.material) ? gridRef.current.material : [gridRef.current.material];
        materials.forEach((material) => material.dispose());
      }
      renderer.dispose();
      if (renderer.domElement.parentElement === mount) {
        mount.removeChild(renderer.domElement);
      }
      sceneRef.current = null;
      cameraRef.current = null;
      rendererRef.current = null;
      controlsRef.current = null;
      modelRootRef.current = null;
      gridRef.current = null;
      meshListRef.current = [];
    };
  }, [onSelect]);

  useEffect(() => {
    if (!models.length) {
      setGeometries({});
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    Promise.allSettled(models.map(async (model) => ({
      modelId: model.id,
      geometry: await getGeometry(model.id),
    })))
      .then((results) => {
        if (cancelled) return;
        const entries: Array<[string, ModelGeometry]> = [];
        const failures: string[] = [];
        results.forEach((result, index) => {
          if (result.status === "fulfilled") {
            entries.push([result.value.modelId, result.value.geometry]);
          } else {
            const reason = result.reason instanceof Error ? result.reason.message : String(result.reason);
            failures.push(`${models[index]?.name ?? "Unbekanntes Modell"}: ${reason}`);
          }
        });
        setGeometries(Object.fromEntries(entries));
        setError(failures.join(" | "));
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "3D-Geometrie konnte nicht geladen werden.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [modelIdsKey]);

  useEffect(() => {
    const root = modelRootRef.current;
    const scene = sceneRef.current;
    if (!root || !scene) return;

    disposeRoot(root);
    const oldGrid = gridRef.current;
    if (oldGrid) {
      scene.remove(oldGrid);
      oldGrid.geometry.dispose();
      const materials = Array.isArray(oldGrid.material) ? oldGrid.material : [oldGrid.material];
      materials.forEach((material) => material.dispose());
      gridRef.current = null;
    }
    meshListRef.current = [];

    const loaded = models
      .map((model) => ({ model, geometry: geometries[model.id] }))
      .filter((entry) => entry.geometry && entry.geometry.indices.length > 0);
    if (!loaded.length) return;

    let minX = Infinity;
    let minY = Infinity;
    let minZ = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    let maxZ = -Infinity;
    loaded.forEach(({ geometry }) => {
      if (!geometry) return;
      for (let index = 0; index < geometry.vertices.length; index += 3) {
        minX = Math.min(minX, geometry.vertices[index]);
        minY = Math.min(minY, geometry.vertices[index + 1]);
        minZ = Math.min(minZ, geometry.vertices[index + 2]);
        maxX = Math.max(maxX, geometry.vertices[index]);
        maxY = Math.max(maxY, geometry.vertices[index + 1]);
        maxZ = Math.max(maxZ, geometry.vertices[index + 2]);
      }
    });
    const centerX = (minX + maxX) / 2;
    const centerY = (minY + maxY) / 2;
    const centerZ = (minZ + maxZ) / 2;
    const spanX = Math.max(maxX - minX, 1);
    const spanY = Math.max(maxY - minY, 1);
    const spanZ = Math.max(maxZ - minZ, 1);
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (camera && controls) {
      const diagonal = Math.hypot(spanX, spanY, spanZ);
      const verticalFov = camera.fov * Math.PI / 180;
      const horizontalFov = 2 * Math.atan(Math.tan(verticalFov / 2) * camera.aspect);
      const limitingHalfFov = Math.min(verticalFov, horizontalFov) / 2;
      const viewDirectionLength = Math.hypot(1, 0.72, 1);
      const fitDistance = diagonal / (2 * Math.sin(limitingHalfFov)) * 1.08 / viewDirectionLength;
      fitDistanceRef.current = Math.max(fitDistance, 0.1);
      const largestSpan = Math.max(spanX, spanY, spanZ);
      camera.near = Math.max(largestSpan * 1e-6, 0.001);
      camera.far = Math.max(largestSpan * 100, 1000);
      camera.updateProjectionMatrix();
      controls.minDistance = Math.max(largestSpan * 1e-6, 0.1);
      controls.maxDistance = Math.max(largestSpan * 1000, 100000);
    }

    loaded.forEach(({ model, geometry }) => {
      if (!geometry) return;
      const opaquePositions: number[] = [];
      const opaqueColors: number[] = [];
      const opaqueElementIds: number[] = [];
      const transparentPositions: number[] = [];
      const transparentColors: number[] = [];
      const transparentElementIds: number[] = [];
      const faceCount = geometry.indices.length / 3;
      for (let face = 0; face < faceCount; face += 1) {
        const { color, opacity } = parseColor(geometry.faceColors[face] ?? "#c5c9cc");
        const elementId = geometry.faceElementIds[face];
        if (elementId === undefined || opacity <= 0.01) continue;
        const isTransparent = opacity < 0.999;
        const positions = isTransparent ? transparentPositions : opaquePositions;
        const colors = isTransparent ? transparentColors : opaqueColors;
        const firstIndex = face * 3;
        for (let corner = 0; corner < 3; corner += 1) {
          const vertexIndex = geometry.indices[firstIndex + corner] * 3;
          const x = geometry.vertices[vertexIndex] - centerX;
          const y = geometry.vertices[vertexIndex + 1] - centerY;
          const z = geometry.vertices[vertexIndex + 2] - centerZ;
          positions.push(x, z, -y);
          colors.push(color.r, color.g, color.b);
          if (isTransparent) colors.push(opacity);
        }
        (isTransparent ? transparentElementIds : opaqueElementIds).push(elementId);
      }
      const modelGroup = new Group();
      modelGroup.name = model.name;
      modelGroup.userData.modelId = model.id;
      modelGroup.visible = model.visible;

      const addMesh = (
        positions: number[],
        colors: number[],
        faceElementIds: number[],
        colorSize: 3 | 4,
      ) => {
        if (!positions.length) return;
        const bufferGeometry = new BufferGeometry();
        bufferGeometry.setAttribute("position", new BufferAttribute(new Float32Array(positions), 3));
        const colorBuffer = new Float32Array(colors);
        bufferGeometry.setAttribute("color", new BufferAttribute(colorBuffer.slice(), colorSize));
        bufferGeometry.computeVertexNormals();
        bufferGeometry.computeBoundingSphere();
        const material = new MeshStandardMaterial({
          vertexColors: true,
          side: DoubleSide,
          roughness: 0.78,
          metalness: 0.04,
          transparent: colorSize === 4,
          depthWrite: colorSize !== 4,
        });
        const mesh = new Mesh(bufferGeometry, material) as RenderedElementMesh;
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.userData = { modelId: model.id, faceElementIds, baseColors: colorBuffer, colorSize };
        modelGroup.add(mesh);
        meshListRef.current.push(mesh);
      };

      addMesh(opaquePositions, opaqueColors, opaqueElementIds, 3);
      addMesh(transparentPositions, transparentColors, transparentElementIds, 4);
      root.add(modelGroup);
    });

    const gridSize = Math.max(spanX, spanY, 1) * 1.15;
    const divisions = Math.min(120, Math.max(12, Math.round(gridSize / Math.max(gridSize / 20, 0.1))));
    const grid = new GridHelper(gridSize, divisions, 0x7290a8, 0x52677b);
    grid.position.y = minZ - centerZ - Math.max(spanZ * 0.025, 0.04);
    const gridMaterial = Array.isArray(grid.material) ? grid.material : [grid.material];
    gridMaterial.forEach((material) => {
      material.transparent = true;
      material.opacity = 0.34;
      material.depthWrite = false;
    });
    grid.visible = showGrid;
    scene.add(grid);
    gridRef.current = grid;

    if (
      models.every((model) => geometries[model.id] !== undefined)
      && fittedRevisionRef.current !== revision
    ) {
      if (camera && controls) {
        camera.up.set(0, 1, 0);
        camera.position.set(fitDistanceRef.current, fitDistanceRef.current * 0.72, fitDistanceRef.current);
        controls.target.set(0, 0, 0);
        controls.update();
        camera.lookAt(0, 0, 0);
        fittedRevisionRef.current = revision;
      }
    }
  }, [geometries, modelIdsKey, revision]);

  useEffect(() => {
    models.forEach((model) => {
      const modelGroup = modelRootRef.current?.children.find((child) => child.userData.modelId === model.id);
      if (modelGroup) modelGroup.visible = model.visible;
    });
  }, [models]);

  useEffect(() => {
    if (gridRef.current) gridRef.current.visible = showGrid;
  }, [showGrid]);

  useEffect(() => {
    const controls = controlsRef.current;
    if (!controls) return;
    controls.mouseButtons = mode === "pan"
      ? { LEFT: MOUSE.PAN, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.ROTATE }
      : { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.PAN };
  }, [mode]);

  useEffect(() => {
    const highlightColor = new Color("#f0aa4e");
    meshListRef.current.forEach((mesh) => {
      const colorAttribute = mesh.geometry.getAttribute("color") as BufferAttribute;
      const target = colorAttribute.array as Float32Array;
      const { faceElementIds, baseColors, modelId, colorSize } = mesh.userData;
      faceElementIds.forEach((elementId, face) => {
        const isSelected = selectedKey === `${modelId}:${elementId}`;
        for (let corner = 0; corner < 3; corner += 1) {
          const vertexColorOffset = face * colorSize * 3 + corner * colorSize;
          target[vertexColorOffset] = isSelected ? highlightColor.r : baseColors[vertexColorOffset];
          target[vertexColorOffset + 1] = isSelected ? highlightColor.g : baseColors[vertexColorOffset + 1];
          target[vertexColorOffset + 2] = isSelected ? highlightColor.b : baseColors[vertexColorOffset + 2];
        }
      });
      colorAttribute.needsUpdate = true;
    });
  }, [selectedKey, geometries]);

  function setView(preset: ViewPreset) {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    const distance = fitDistanceRef.current;
    camera.up.set(0, 1, 0);
    if (preset === "top") {
      camera.up.set(0, 0, -1);
      camera.position.set(0, distance * 1.65, 0);
    } else if (preset === "front") {
      camera.position.set(0, distance * 0.45, distance * 1.6);
    } else if (preset === "side") {
      camera.position.set(distance * 1.6, distance * 0.45, 0);
    } else {
      camera.position.set(distance, distance * 0.72, distance);
    }
    controls.target.set(0, 0, 0);
    controls.update();
    camera.lookAt(0, 0, 0);
  }

  return (
    <div className="ifc-viewer">
      <div className="viewer-tools">
        <div className="tool-group">
          <button className={mode === "orbit" ? "tool-active" : ""} type="button" title="Drehen" onClick={() => setMode("orbit")}><Rotate3D size={16} /><span>Drehen</span></button>
          <button className={mode === "pan" ? "tool-active" : ""} type="button" title="Verschieben" onClick={() => setMode("pan")}><Move size={15} /><span>Pan</span></button>
        </div>
        <div className="tool-group">
          <button type="button" title="Ansicht zurücksetzen" onClick={() => setView("home")}><Home size={15} /></button>
          <button type="button" title="Draufsicht" onClick={() => setView("top")}><Scan size={15} /></button>
          <button type="button" title="Vorderansicht" onClick={() => setView("front")}><Square size={15} /></button>
          <button type="button" title="Seitenansicht" onClick={() => setView("side")}><PanelRight size={15} /></button>
        </div>
        <span className="viewer-help">Linke Maustaste: {mode === "orbit" ? "drehen" : "verschieben"}</span>
      </div>
      <div className="viewer-canvas-inner">
        <div className="viewer-render-target" ref={mountRef} />
        {loading && <div className="viewer-state"><LoaderCircle className="spin" size={20} /><span>IFC-Geometrie wird geladen …</span></div>}
        {!loading && error && hasGeometry && <div className="viewer-warning">{error}</div>}
        {!loading && error && !hasGeometry && <div className="viewer-state viewer-error">{error}</div>}
        {!loading && !error && !hasGeometry && (
          <div className="viewer-state">
            {geometryFailure
              ? `3D-Geometrie konnte nicht erzeugt werden: ${geometryFailure}`
              : "Für die geladenen Modelle ist keine 3D-Geometrie verfügbar."}
          </div>
        )}
      </div>
    </div>
  );
}
