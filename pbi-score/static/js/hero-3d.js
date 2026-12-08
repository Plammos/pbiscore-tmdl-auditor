/**
 * Hero 3D Scene — Three.js WebGL
 * Floating Power BI dashboard (HeroSemFundo.png) with holographic
 * platform rings, ambient particles, bloom glow, and mouse parallax.
 */

import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

// ─── Deferred init — wait for container to have size ───
function init() {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    const container = document.getElementById('hero-3d-container');
    if (!container) return;

    const w = container.clientWidth;
    const h = container.clientHeight;

    if (w === 0 || h === 0) {
        requestAnimationFrame(init);
        return;
    }

    // ─── Config ───
    const isMobile = window.innerWidth < 768;
    const CONFIG = {
        bloom: { strength: isMobile ? 0 : 0.55, radius: 0.3, threshold: 0.35 },
        particles: isMobile ? 35 : 90,
        dpr: Math.min(window.devicePixelRatio, isMobile ? 1 : 2),
    };

    const TEAL = new THREE.Color(0x07b6d5);
    const GOLD = new THREE.Color(0xffd700);
    const CYAN = new THREE.Color(0x00ffff);

    // ─── Renderer ───
    const renderer = new THREE.WebGLRenderer({ antialias: !isMobile, alpha: true, premultipliedAlpha: false });
    renderer.setPixelRatio(CONFIG.dpr);
    renderer.setSize(w, h);
    renderer.toneMapping = THREE.NoToneMapping;
    container.appendChild(renderer.domElement);

    // ─── Scene & Camera ───
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, w / h, 0.1, 100);
    camera.position.set(0, 1.2, 6.5);
    camera.lookAt(0, 0.2, 0);

    // ─── Post-processing ───
    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, camera));

    if (!isMobile) {
        const bloom = new UnrealBloomPass(
            new THREE.Vector2(w, h),
            CONFIG.bloom.strength,
            CONFIG.bloom.radius,
            CONFIG.bloom.threshold,
        );
        composer.addPass(bloom);
    }

    composer.addPass(new OutputPass());

    // ─── Pivot Group (for auto-rotation) ───
    const pivot = new THREE.Group();
    scene.add(pivot);

    // ─── Dashboard Plane (HeroSemFundo.png) ───
    const textureLoader = new THREE.TextureLoader();
    textureLoader.load('/static/images/hero-dashboard.webp', (texture) => {
        texture.colorSpace = THREE.SRGBColorSpace;
        const aspect = texture.image.width / texture.image.height;
        const planeW = 5.2;
        const planeH = planeW / aspect;

        const geo = new THREE.PlaneGeometry(planeW, planeH);
        const mat = new THREE.MeshBasicMaterial({
            map: texture,
            transparent: true,
            depthWrite: false,
            side: THREE.DoubleSide,
        });

        const dashboard = new THREE.Mesh(geo, mat);
        dashboard.position.set(0, 0.5, 0);
        dashboard.rotation.x = -0.12;  // subtle tilt
        dashboard.name = 'dashboard';
        pivot.add(dashboard);
    });

    // ─── Holographic Platform Rings ───
    const platform = (() => {
        const group = new THREE.Group();
        group.name = 'platform';

        [
            { inner: 2.2, outer: 2.32, color: TEAL, y: -1.4, speed: 0.003, opacity: 0.5 },
            { inner: 2.7, outer: 2.8, color: CYAN, y: -1.45, speed: -0.004, opacity: 0.35 },
            { inner: 3.2, outer: 3.28, color: GOLD, y: -1.5, speed: 0.002, opacity: 0.25 },
        ].forEach((cfg) => {
            const mesh = new THREE.Mesh(
                new THREE.RingGeometry(cfg.inner, cfg.outer, 96),
                new THREE.MeshBasicMaterial({
                    color: cfg.color,
                    transparent: true,
                    opacity: cfg.opacity,
                    side: THREE.DoubleSide,
                }),
            );
            mesh.rotation.x = -Math.PI / 2;
            mesh.position.y = cfg.y;
            mesh.userData.speed = cfg.speed;
            group.add(mesh);
        });

        return group;
    })();
    pivot.add(platform);

    // ─── Particles ───
    const particles = (() => {
        const count = CONFIG.particles;
        const positions = new Float32Array(count * 3);
        const sizes = new Float32Array(count);

        for (let i = 0; i < count; i++) {
            positions[i * 3] = (Math.random() - 0.5) * 10;
            positions[i * 3 + 1] = (Math.random() - 0.5) * 7;
            positions[i * 3 + 2] = (Math.random() - 0.5) * 5;
            sizes[i] = Math.random() * 0.03 + 0.015;
        }

        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));

        const mat = new THREE.PointsMaterial({
            color: TEAL,
            size: 0.04,
            transparent: true,
            opacity: 0.6,
            blending: THREE.AdditiveBlending,
            depthWrite: false,
        });

        return new THREE.Points(geo, mat);
    })();
    pivot.add(particles);

    // ─── Lights ───
    scene.add(new THREE.AmbientLight(0xffffff, 0.5));

    const tealLight = new THREE.PointLight(TEAL, 4, 18);
    tealLight.position.set(-3, 3, 5);
    scene.add(tealLight);

    const goldLight = new THREE.PointLight(GOLD, 2, 14);
    goldLight.position.set(3, -1, 4);
    scene.add(goldLight);

    const rimLight = new THREE.PointLight(0x4488ff, 1.5, 12);
    rimLight.position.set(0, 4, -3);
    scene.add(rimLight);

    // ─── Mouse Parallax ───
    const mouse = { x: 0, y: 0 };
    const target = { x: 0, y: 0 };

    let mouseThrottle = false;
    document.addEventListener('mousemove', function(e) {
        if (mouseThrottle) return;
        mouseThrottle = true;
        requestAnimationFrame(function() {
            mouse.x = (e.clientX / window.innerWidth) * 2 - 1;
            mouse.y = -(e.clientY / window.innerHeight) * 2 + 1;
            mouseThrottle = false;
        });
    });

    // ─── Animation Loop ───
    const clock = new THREE.Clock();
    let animationId = null;

    function animate() {
        animationId = requestAnimationFrame(animate);
        const t = clock.getElapsedTime();

        // Mouse parallax
        target.x += (mouse.x * 0.6 - target.x) * 0.035;
        target.y += (mouse.y * 0.35 - target.y) * 0.035;
        camera.position.x = target.x;
        camera.position.y = 1.2 + target.y * 0.5;
        camera.lookAt(0, 0.2, 0);

        // Auto-rotation (subtle)
        pivot.rotation.y = Math.sin(t * 0.12) * 0.1;

        // Dashboard float
        const dashboard = pivot.getObjectByName('dashboard');
        if (dashboard) {
            dashboard.position.y = 0.5 + Math.sin(t * 0.7) * 0.1;
            dashboard.rotation.x = -0.12 + Math.sin(t * 0.5) * 0.02;
        }

        // Platform rings rotation
        platform.children.forEach((ring) => {
            ring.rotation.z += ring.userData.speed;
        });

        // Particle drift
        const positions = particles.geometry.attributes.position.array;
        for (let i = 0; i < positions.length; i += 3) {
            positions[i + 1] += Math.sin(t + i) * 0.0008;
            positions[i] += Math.cos(t * 0.5 + i) * 0.0004;
        }
        particles.geometry.attributes.position.needsUpdate = true;

        composer.render();
    }

    animate();

    // ─── Pause when off-screen ───
    const heroObserver = new IntersectionObserver(function(entries) {
        entries.forEach(function(entry) {
            if (entry.isIntersecting) {
                if (!animationId) animationId = requestAnimationFrame(animate);
            } else {
                if (animationId) { cancelAnimationFrame(animationId); animationId = null; }
            }
        });
    }, { threshold: 0 });
    heroObserver.observe(container);

    // ─── Resize (debounced) ───
    let resizeTimer;
    window.addEventListener('resize', function() {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(function() {
            const cw = container.clientWidth;
            const ch = container.clientHeight;
            if (cw === 0 || ch === 0) return;
            camera.aspect = cw / ch;
            camera.updateProjectionMatrix();
            renderer.setSize(cw, ch);
            composer.setSize(cw, ch);
        }, 150);
    });
}

// Start after DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
} else {
    requestAnimationFrame(init);
}
