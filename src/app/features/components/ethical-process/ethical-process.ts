import { isPlatformBrowser } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  NgZone,
  OnDestroy,
  PLATFORM_ID,
  inject,
} from '@angular/core';

import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

import { StoreService } from '../../../core/cart/store.service';

@Component({
  selector: 'app-ethical-process',
  templateUrl: './ethical-process.html',
  styleUrl: './ethical-process.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EthicalProcess implements AfterViewInit, OnDestroy {
  private readonly platformId = inject(PLATFORM_ID);
  private readonly ngZone = inject(NgZone);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly store = inject(StoreService);

  protected readonly processItems = [
    {
      number: '01',
      key: 'ethical_source',
      title: 'SOURCED',
      description: 'We carefully consider the origin and quality of every material used in our products.',
      image: '/assets/source.jpeg',
    },
    {
      number: '02',
      key: 'ethical_refined',
      title: 'REFINED',
      description: 'Materials are refined with attention to quality, texture and long-term performance.',
      image: '/assets/refined.jpeg',
    },
    {
      number: '03',
      key: 'ethical_crafted',
      title: 'CRAFTED',
      description: 'Skilled craftsmanship brings every material together with thoughtful design.',
      image: '/assets/crafted.jpeg',
    },
    {
      number: '04',
      key: 'ethical_carried',
      title: 'CARRIED',
      description: 'The finished piece is designed to become something you can carry and keep for years.',
      image: '/assets/carried.jpeg',
    },
  ];

  private mm?: gsap.MatchMedia;

  protected media(key: string, fallback: string): string {
    return this.store.info()?.home_media?.[key] || fallback;
  }

  ngAfterViewInit(): void {
    if (!isPlatformBrowser(this.platformId)) return;
    this.ngZone.runOutsideAngular(() => this.init());
  }

  private init(): void {
    gsap.registerPlugin(ScrollTrigger);
    const root = this.host.nativeElement;
    this.mm = gsap.matchMedia(root);
    this.mm.add('(prefers-reduced-motion: no-preference)', () => this.animate(root));
  }

  private animate(root: HTMLElement): void {
    const heading = root.querySelector('.process-heading');
    if (!heading) return;

    gsap.timeline({
      defaults: { ease: 'power3.out' },
      scrollTrigger: {
        trigger: heading,
        start: 'clamp(top 85%)',
        fastScrollEnd: true,
        onLeave: (self) => self.animation?.progress(1),
      },
    }).from(heading, { autoAlpha: 0, y: 35, duration: 0.8 });

    const cards = Array.from(root.querySelectorAll<HTMLElement>('.process-card'));
    const images = cards
      .map((card) => card.querySelector('.process-image'))
      .filter((image): image is HTMLImageElement => !!image);

    gsap.set(cards, { autoAlpha: 0, y: 45 });
    gsap.set(images, { scale: 1.14 });

    ScrollTrigger.batch(cards, {
      start: 'clamp(top 88%)',
      onEnter: (batch) => {
        gsap.to(batch, {
          autoAlpha: 1,
          y: 0,
          duration: 0.8,
          stagger: 0.12,
          ease: 'power3.out',
        });
        gsap.to(
          batch
            .map((card) => card.querySelector('.process-image'))
            .filter((image): image is Element => !!image),
          { scale: 1, duration: 1.2, stagger: 0.12, ease: 'power2.out' },
        );
      },
      onLeave: (batch) => {
        gsap.set(batch, { autoAlpha: 1, y: 0, overwrite: true });
        gsap.set(
          batch
            .map((card) => card.querySelector('.process-image'))
            .filter((image): image is Element => !!image),
          { scale: 1, overwrite: true },
        );
      },
    });
  }

  ngOnDestroy(): void {
    this.mm?.revert();
  }
}
