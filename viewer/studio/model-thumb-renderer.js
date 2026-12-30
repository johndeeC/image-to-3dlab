// The three.js half of the Library thumbnails: one small renderer, reused for every row.
//
// Kept apart from model-thumbs.js so the planning, caching and queueing can be tested under
// Node without WebGL. Everything a render allocates (geometry, materials, textures) is
// disposed straight after the frame; the small context is reused and can be dropped with
// dispose().

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const SIZE = 320;
const FOV = 32;

export function createThumbnailRenderer({ size = SIZE } = {}) {
  let renderer = null;
  let loader = null;
  let room = null;   // soft room reflections: metal with nothing to reflect rendered black

  const context = () => {
    if (renderer) return renderer;
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(1);
    renderer.setSize(size, size, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    loader = new GLTFLoader();
    const pmrem = new THREE.PMREMGenerator(renderer);
    room = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();
    return renderer;
  };

  const disposeObject = (root) => {
    root.traverse((object) => {
      object.geometry?.dispose();
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      for (const material of materials) {
        if (!material) continue;
        for (const value of Object.values(material)) if (value?.isTexture) value.dispose();
        material.dispose();
      }
    });
  };

  return {
    async render(url) {
      const target = context();
      const gltf = await loader.loadAsync(url);
      const scene = new THREE.Scene();
      const root = gltf.scene;
      scene.add(root);
      scene.environment = room;
      // the room lights the model too, so the lamps are dimmer than before it (2.4 and 2.2)
      scene.add(new THREE.HemisphereLight(0xffffff, 0x2a211c, 1.1));
      const key = new THREE.DirectionalLight(0xffffff, 1.3);
      key.position.set(2, 4, 3);
      scene.add(key);

      // Frame the model the way the viewer does: its bounding box, a little breathing room.
      const box = new THREE.Box3().setFromObject(root);
      const extent = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      const radius = Math.max(extent.x, extent.y, extent.z) || 1;
      const camera = new THREE.PerspectiveCamera(FOV, 1, radius / 100, radius * 30);
      const distance = (radius / 2) / Math.tan((FOV * Math.PI / 180) / 2) * 1.2;
      camera.position.copy(center)
        .add(new THREE.Vector3(0.55, 0.25, 1).normalize().multiplyScalar(distance));
      camera.lookAt(center);

      target.render(scene, camera);
      const data = target.domElement.toDataURL('image/webp', 0.86);   // a browser that cannot write WebP answers with a PNG
      disposeObject(root);
      return data;
    },
    dispose() {
      room?.dispose();
      room = null;
      renderer?.dispose();
      renderer?.forceContextLoss?.();
      renderer = null;
      loader = null;
    },
  };
}
