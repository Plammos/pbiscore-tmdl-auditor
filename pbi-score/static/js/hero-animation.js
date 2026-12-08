/**
 * Hero Section Circuit Animation
 * Renders glowing circuit traces that flow from anchor points on the notebook base.
 * Circuits extend outward in ortholinear (90°) paths with neon glow effects.
 */

const canvas = document.createElement('canvas');
canvas.id = 'hero-canvas';
document.body.prepend(canvas);
const ctx = canvas.getContext('2d');

let width, height;
let circuits = [];
let animationId = null;

// Anchor points as percentages of the hero image bounding box
const ANCHORS = [
    { xPct: 0.15, yPct: 0.85, directions: ['left', 'down'] },
    { xPct: 0.85, yPct: 0.85, directions: ['right', 'down'] },
    { xPct: 0.05, yPct: 0.70, directions: ['left'] },
    { xPct: 0.95, yPct: 0.70, directions: ['right'] },
    { xPct: 0.50, yPct: 0.95, directions: ['down'] },
];

const config = {
    particleCount: 25,
    colors: ['#00FFFF', '#07b6d5', '#3b82f6'],
    baseSpeed: 1.6,
    glowBlur: 10,
    anchorPulseRadius: 3.5,
};

function resize() {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
}

function getImageRect() {
    const heroImg = document.querySelector('.hero-visual img');
    if (heroImg) {
        return heroImg.getBoundingClientRect();
    }
    return { left: width / 2 - 200, top: height * 0.2, width: 400, height: 300 };
}

function anchorToViewport(anchor) {
    const rect = getImageRect();
    return {
        x: rect.left + anchor.xPct * rect.width,
        y: rect.top + anchor.yPct * rect.height,
        directions: anchor.directions,
    };
}

function pickDirection(directions) {
    const dir = directions[Math.floor(Math.random() * directions.length)];
    switch (dir) {
        case 'left': return { vx: -1, vy: 0 };
        case 'right': return { vx: 1, vy: 0 };
        case 'up': return { vx: 0, vy: -1 };
        case 'down': return { vx: 0, vy: 1 };
        default: return { vx: 0, vy: 1 };
    }
}

class Circuit {
    constructor() {
        this.reset();
    }

    reset() {
        const anchor = ANCHORS[Math.floor(Math.random() * ANCHORS.length)];
        const pos = anchorToViewport(anchor);

        // Small random offset from anchor so traces don't stack exactly
        this.x = pos.x + (Math.random() - 0.5) * 12;
        this.y = pos.y + (Math.random() - 0.5) * 8;

        this.path = [{ x: this.x, y: this.y }];
        this.color = config.colors[Math.floor(Math.random() * config.colors.length)];
        this.life = 0;
        this.maxLife = 90 + Math.random() * 120;
        this.speed = config.baseSpeed + Math.random() * 0.6;
        this.thickness = Math.random() > 0.85 ? 2 : 1.2;

        const dir = pickDirection(pos.directions);
        this.vx = dir.vx * this.speed;
        this.vy = dir.vy * this.speed;

        this.turnChance = 0.015;
        this.anchorPos = pos;
    }

    update() {
        this.life++;
        this.x += this.vx;
        this.y += this.vy;

        // Random 90-degree turns (maintain general outward direction)
        if (Math.random() < this.turnChance) {
            if (this.vx !== 0) {
                this.vx = 0;
                this.vy = (Math.random() > 0.5 ? 1 : -1) * this.speed;
            } else {
                this.vy = 0;
                this.vx = (Math.random() > 0.5 ? 1 : -1) * this.speed;
            }
            this.path.push({ x: this.x, y: this.y });
        }

        if (this.life % 10 === 0) {
            this.path.push({ x: this.x, y: this.y });
        }

        if (this.life > this.maxLife ||
            this.x < -20 || this.x > width + 20 ||
            this.y < -20 || this.y > height + 20) {
            this.reset();
        }
    }

    draw() {
        const alpha = Math.max(0, 1 - this.life / this.maxLife);

        ctx.beginPath();
        ctx.strokeStyle = this.color;
        ctx.lineWidth = this.thickness;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.shadowBlur = config.glowBlur;
        ctx.shadowColor = this.color;

        if (this.path.length > 0) {
            ctx.moveTo(this.path[0].x, this.path[0].y);
            for (let i = 1; i < this.path.length; i++) {
                ctx.lineTo(this.path[i].x, this.path[i].y);
            }
            ctx.lineTo(this.x, this.y);
        }

        ctx.globalAlpha = alpha;
        ctx.stroke();
        ctx.globalAlpha = 1;
        ctx.shadowBlur = 0;
    }
}

// Pulsing glow dots at each anchor point
function drawAnchorPulses(time) {
    const pulse = Math.sin(time * 0.003) * 0.4 + 0.6; // 0.2 — 1.0

    ANCHORS.forEach((anchor, i) => {
        const pos = anchorToViewport(anchor);
        const color = config.colors[i % config.colors.length];
        const r = config.anchorPulseRadius * pulse;

        ctx.beginPath();
        ctx.arc(pos.x, pos.y, r, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.shadowBlur = 12;
        ctx.shadowColor = color;
        ctx.globalAlpha = 0.6 * pulse;
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.shadowBlur = 0;
    });
}

function init() {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    let resizeTimer;
    window.addEventListener('resize', function() {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(resize, 150);
    });
    resize();

    for (let i = 0; i < config.particleCount; i++) {
        circuits.push(new Circuit());
    }

    animationId = requestAnimationFrame(animate);

    // Pause animation when canvas is off-screen
    const heroObserver = new IntersectionObserver(function(entries) {
        entries.forEach(function(entry) {
            if (entry.isIntersecting) {
                if (!animationId) animationId = requestAnimationFrame(animate);
            } else {
                if (animationId) { cancelAnimationFrame(animationId); animationId = null; }
            }
        });
    }, { threshold: 0 });
    heroObserver.observe(canvas);
}

function animate(time) {
    ctx.clearRect(0, 0, width, height);

    drawAnchorPulses(time);

    circuits.forEach(c => {
        c.update();
        c.draw();
    });

    animationId = requestAnimationFrame(animate);
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
} else {
    init();
}
