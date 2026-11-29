import { ChangeDetectionStrategy, Component, inject } from '@angular/core';

import { SeoService } from '../../core/seo/seo.service';
import { EthicalProcess } from '../../features/components/ethical-process/ethical-process';

@Component({
  selector: 'app-about-page',
  imports: [EthicalProcess],
  template: `
    <main class="about-page">
      <section class="about-intro">
        <div class="about-heading" data-aos="fade-up">
          <span class="eyebrow">Our story · Chennai, India</span>
          <h1 class="about-title">Made by hand.<em>Made to last.</em></h1>
        </div>
        <p class="about-copy" data-aos="fade-up" data-aos-delay="120">
          SPUNI is a small Chennai atelier creating leather goods with a
          hands-on approach. From cutting and stitching to finishing, every piece
          is made by hand in our workshop with care for how it feels, works and lasts.
        </p>
      </section>
      <app-ethical-process />
    </main>
  `,
  styles: `
    .about-page { display: block; }
    .about-intro {
      position: relative;
      isolation: isolate;
      overflow: hidden;
      display: grid;
      grid-template-columns: minmax(0, 1.05fr) minmax(0, .85fr);
      align-items: center;
      gap: clamp(40px, 8vw, 120px);
      min-height: 56svh;
      padding: clamp(90px, 12vw, 150px) max(var(--gutter), calc((100vw - 1320px) / 2));
      background: radial-gradient(55% 85% at 100% 50%, rgba(201, 166, 107, .12), transparent 75%), var(--brown);
      color: var(--cream);
    }
    .about-intro::after {
      content: '';
      position: absolute;
      z-index: -1;
      top: 50%;
      right: -12vw;
      width: min(45vw, 640px);
      aspect-ratio: 1;
      border: 1px solid rgba(201, 166, 107, .2);
      border-radius: 50%;
      transform: translateY(-50%);
      pointer-events: none;
    }
    .about-heading { position: relative; z-index: 1; }
    .about-heading .eyebrow { margin-bottom: 24px; color: var(--gold-light); }
    .about-title {
      margin: 0;
      font-family: var(--font-display);
      font-size: clamp(3.4rem, 7vw, 6.5rem);
      font-weight: 500;
      letter-spacing: -.035em;
      line-height: .94;
    }
    .about-title em { display: block; color: var(--gold-light); font-weight: 400; }
    .about-copy {
      position: relative;
      z-index: 1;
      max-width: 42ch;
      margin: 0;
      padding-left: clamp(20px, 3vw, 34px);
      border-left: 1px solid rgba(201, 166, 107, .6);
      color: rgba(238, 227, 210, .88);
      font-family: var(--font-serif);
      font-size: clamp(1.08rem, 1.45vw, 1.32rem);
      line-height: 1.8;
    }
    @media (max-width: 767px) {
      .about-intro {
        grid-template-columns: 1fr;
        gap: 34px;
        min-height: auto;
        padding: 88px var(--gutter) 96px;
      }
      .about-title { font-size: clamp(3.3rem, 14vw, 5rem); }
      .about-intro::after { right: -34vw; width: 80vw; }
      .about-copy { max-width: 39ch; }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AboutPage {
  constructor() {
    inject(SeoService).set({
      title: 'Our Story',
      description: 'Meet SPUNI, the Chennai atelier behind our thoughtful materials and considered leather craftsmanship.',
      path: '/about',
    });
  }
}
