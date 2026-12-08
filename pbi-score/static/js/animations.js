/**
 * PBI Score — Landing Page Animations
 * Scroll reveal, counter-up, 3D tilt, scroll progress, smooth scroll
 */

(function () {
    'use strict';

    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    /* ═══════ SCROLL — element refs (unified handler below) ═══════ */
    const progressBar = document.querySelector('.scroll-progress');
    const navbar = document.getElementById('navbar');

    /* ═══════ SCROLL REVEAL ═══════ */
    if (!prefersReduced) {
        const reveals = document.querySelectorAll('.reveal');
        if (reveals.length) {
            const observer = new IntersectionObserver((entries) => {
                entries.forEach((entry, i) => {
                    if (entry.isIntersecting) {
                        const el = entry.target;
                        const siblings = el.parentElement
                            ? Array.from(el.parentElement.children).filter(c => c.classList.contains('reveal'))
                            : [];
                        const idx = siblings.indexOf(el);
                        const delay = idx >= 0 ? idx * 100 : 0;

                        setTimeout(() => {
                            el.classList.add('visible');
                        }, delay);

                        observer.unobserve(el);
                    }
                });
            }, { threshold: 0.1, rootMargin: '0px 0px -40px 0px' });

            reveals.forEach(el => observer.observe(el));
        }
    } else {
        document.querySelectorAll('.reveal').forEach(el => el.classList.add('visible'));
    }

    /* ═══════ COUNTER-UP ANIMATION ═══════ */
    const counters = document.querySelectorAll('[data-target]');
    if (counters.length) {
        const counterObserver = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (!entry.isIntersecting) return;
                const el = entry.target;
                const target = parseInt(el.dataset.target, 10);
                const suffix = el.dataset.suffix || '';
                const duration = 1200;
                const start = performance.now();

                if (isNaN(target)) return;

                function update(now) {
                    const elapsed = now - start;
                    const progress = Math.min(elapsed / duration, 1);
                    const ease = 1 - Math.pow(1 - progress, 3);
                    const current = Math.round(ease * target);
                    el.textContent = current + suffix;

                    if (progress < 1) {
                        requestAnimationFrame(update);
                    }
                }

                if (!prefersReduced) {
                    requestAnimationFrame(update);
                } else {
                    el.textContent = target + suffix;
                }

                counterObserver.unobserve(el);
            });
        }, { threshold: 0.3 });

        counters.forEach(el => counterObserver.observe(el));
    }

    /* ═══════ SPOTLIGHT & 3D CARD TILT ═══════ */
    if (!prefersReduced) {
        // Spotlight Tracking (Injects --mouse-x and --mouse-y for CSS Radial Gradients)
        const spotlightCards = document.querySelectorAll('.dimension-card, .painpoint-card');
        spotlightCards.forEach(card => {
            card.addEventListener('mouseenter', () => {
                card._rect = card.getBoundingClientRect();
            });
            card.addEventListener('mousemove', (e) => {
                const rect = card._rect || card.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;
                card.style.setProperty('--mouse-x', `${x}px`);
                card.style.setProperty('--mouse-y', `${y}px`);
            });
        });

        // 3D Tilt Effect
        const tiltCards = document.querySelectorAll('.gradient-card');
        tiltCards.forEach(card => {
            card.addEventListener('mouseenter', () => {
                card._rect = card.getBoundingClientRect();
            });
            card.addEventListener('mousemove', (e) => {
                const rect = card._rect || card.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;
                const centerX = rect.width / 2;
                const centerY = rect.height / 2;
                const rotateX = ((y - centerY) / centerY) * -4;
                const rotateY = ((x - centerX) / centerX) * 4;

                card.style.transform =
                    `perspective(1000px) rotateX(${rotateX}deg) rotateY(${rotateY}deg) translateY(-4px)`;
            });

            card.addEventListener('mouseleave', () => {
                card.style.transform = '';
            });
        });
    }

    /* ═══════ PARALLAX ELEMENTS (driven by unified scroll handler) ═══════ */
    const parallaxElements = !prefersReduced
        ? document.querySelectorAll('.preview-img, .hero-orb-1, .hero-orb-2')
        : [];

    /* ═══════ UNIFIED SCROLL HANDLER (rAF batched) ═══════ */
    let ticking = false;
    window.addEventListener('scroll', () => {
        if (!ticking) {
            requestAnimationFrame(() => {
                const scrollY = window.scrollY;

                if (progressBar) {
                    const docHeight = document.documentElement.scrollHeight - window.innerHeight;
                    progressBar.style.width = (docHeight > 0 ? (scrollY / docHeight) * 100 : 0) + '%';
                }

                if (navbar) {
                    navbar.classList.toggle('scrolled', scrollY > 40);
                }

                if (parallaxElements.length) {
                    parallaxElements.forEach((el, index) => {
                        const speed = el.classList.contains('preview-img') ? 0.05 : (index === 1 ? 0.1 : -0.1);
                        el.style.transform = `translateY(${-(scrollY * speed)}px)`;
                    });
                }

                ticking = false;
            });
            ticking = true;
        }
    }, { passive: true });

    /* ═══════ SMOOTH SCROLL FOR ANCHOR LINKS ═══════ */
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', (e) => {
            const target = document.querySelector(anchor.getAttribute('href'));
            if (target) {
                e.preventDefault();
                target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        });
    });


    /* ═══════ HOLOGRAPHIC TUNNEL — pause when off-screen ═══════ */
    const holo = document.querySelector('.how-pipeline-holo');
    if (holo) {
        const holoObserver = new IntersectionObserver(([entry]) => {
            const state = entry.isIntersecting ? 'running' : 'paused';
            holo.style.animationPlayState = state;
            holo.querySelectorAll('*').forEach(el => {
                el.style.animationPlayState = state;
            });
        }, { threshold: 0 });
        holoObserver.observe(holo);
    }

    /* ═══════ PAUSE ANIMATIONS WHEN OFF-SCREEN ═══════ */
    const animatedElements = document.querySelectorAll('.cost-metric-float, .btn-primary, .btn-cta-nav, .upload-icon');
    if (animatedElements.length && !prefersReduced) {
        const animPauseObserver = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                entry.target.style.animationPlayState = entry.isIntersecting ? 'running' : 'paused';
            });
        }, { threshold: 0 });
        animatedElements.forEach(el => {
            el.style.animationPlayState = 'paused';
            animPauseObserver.observe(el);
        });
    }

    /* ═══════ COST SECTION — COUNTER ANIMATION ═══════ */
    const costCards = document.querySelectorAll('.cost-card');
    if (costCards.length) {
        const costObserver = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (!entry.isIntersecting) return;
                const card = entry.target;

                /* Staggered delay based on card index */
                const allCards = Array.from(costCards);
                const idx = allCards.indexOf(card);
                const delay = idx * 200;

                setTimeout(() => {
                    /* Animate counter number */
                    const numEl = card.querySelector('.cost-metric-number[data-count-to]');
                    if (numEl) {
                        const target = parseInt(numEl.dataset.countTo, 10);
                        const prefix = numEl.dataset.prefix || '';
                        const suffix = numEl.dataset.suffix || '';
                        const duration = 2000;
                        const startTime = performance.now();

                        function update(now) {
                            const elapsed = now - startTime;
                            const progress = Math.min(elapsed / duration, 1);
                            const ease = 1 - Math.pow(1 - progress, 3);
                            const current = Math.round(ease * target);
                            numEl.textContent = prefix + current + suffix;
                            if (progress < 1) requestAnimationFrame(update);
                        }

                        if (!prefersReduced) {
                            requestAnimationFrame(update);
                        } else {
                            numEl.textContent = prefix + target + suffix;
                        }
                    }
                }, prefersReduced ? 0 : delay);

                costObserver.unobserve(card);
            });
        }, { threshold: 0.15 });

        costCards.forEach(card => costObserver.observe(card));
    }

})();
