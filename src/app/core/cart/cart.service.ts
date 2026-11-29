import { isPlatformBrowser } from '@angular/common';
import { Injectable, PLATFORM_ID, computed, effect, inject, signal } from '@angular/core';

import type { ProductCard, ProductDetail, QuoteLine } from '../api/models';
import { safeStorage } from '../utils/storage';
import { StoreService } from './store.service';

export interface CartItem {
  product_id: number;
  quantity: number;
  color_id: number | null;
  color_name: string | null;
  personalization_text: string | null;
  name: string;
  slug: string;
  image_url: string | null;
  price_paise: number;
}

const KEY = 'spuni.cart.v1';
export const MAX_QTY = 10;
const MAX_LINES = 30;

export function cartItemKey(item: Pick<CartItem, 'product_id' | 'color_id' | 'personalization_text'>): string {
  return `${item.product_id}:${item.color_id ?? ''}:${item.personalization_text ?? ''}`;
}

export function quoteLineFor(
  item: Pick<CartItem, 'product_id' | 'color_id' | 'personalization_text'>,
  lines: readonly QuoteLine[],
): QuoteLine | undefined {
  const exact = lines.find((line) => cartItemKey(line) === cartItemKey(item));
  if (exact || item.color_id !== null) return exact;
  return lines.find(
    (line) => line.product_id === item.product_id && line.personalization_text === item.personalization_text,
  );
}

/** The bag lives in the browser; prices shown here are display hints only —
 * the server re-prices everything for quotes and checkout. */
@Injectable({ providedIn: 'root' })
export class CartService {
  private readonly isBrowser = isPlatformBrowser(inject(PLATFORM_ID));
  private readonly store = inject(StoreService);

  readonly items = signal<CartItem[]>(this.isBrowser ? this.load() : []);
  readonly drawerOpen = signal(false);
  readonly count = computed(() => this.items().reduce((sum, i) => sum + i.quantity, 0));
  readonly subtotalHint = computed(() => {
    const fee = this.store.info()?.personalization_fee_paise ?? 0;
    return this.items().reduce(
      (sum, i) => sum + (i.price_paise + (i.personalization_text ? fee : 0)) * i.quantity,
      0,
    );
  });
  readonly lines = computed(() => this.items().map((i) => ({
    product_id: i.product_id,
    quantity: i.quantity,
    color_id: i.color_id,
    color_name: i.color_name,
    personalization_text: i.personalization_text,
  })));
  /** Bumps whenever an item is added so the header bag can play its animation. */
  readonly pulse = signal(0);

  constructor() {
    effect(() => {
      const items = this.items();
      if (this.isBrowser) safeStorage.set(KEY, items);
    });
    if (this.isBrowser) {
      window.addEventListener('storage', (event) => {
        if (event.key === KEY) this.items.set(this.load());
      });
    }
  }

  add(
    product: ProductCard | ProductDetail,
    quantity = 1,
    openDrawer = true,
    colorId: number | null = null,
    colorName: string | null = null,
    personalizationText: string | null = null,
  ): void {
    this.items.update((items) => {
      const newKey = cartItemKey({
        product_id: product.id,
        color_id: colorId,
        personalization_text: personalizationText,
      });
      const existing = items.find((i) => cartItemKey(i) === newKey);
      if (existing) {
        return items.map((i) =>
          cartItemKey(i) === newKey
            ? { ...i, quantity: Math.min(MAX_QTY, i.quantity + quantity) }
            : i,
        );
      }
      if (items.length >= MAX_LINES) return items;
      return [
        ...items,
        {
          product_id: product.id,
          quantity: Math.min(MAX_QTY, quantity),
          color_id: colorId,
          color_name: colorName,
          personalization_text: personalizationText,
          name: product.name,
          slug: product.slug,
          image_url: product.image_url,
          price_paise: product.price_paise,
        },
      ];
    });
    this.pulse.update((v) => v + 1);
    if (openDrawer) this.drawerOpen.set(true);
  }

  setQuantity(item: CartItem, quantity: number): void {
    if (quantity <= 0) {
      this.remove(item);
      return;
    }
    const key = cartItemKey(item);
    this.items.update((items) =>
      items.map((i) => (cartItemKey(i) === key ? { ...i, quantity: Math.min(MAX_QTY, quantity) } : i)),
    );
  }

  remove(item: CartItem): void {
    const key = cartItemKey(item);
    this.items.update((items) => items.filter((i) => cartItemKey(i) !== key));
  }

  /** Align local display data with the server quote (prices, names, stock). */
  syncFromQuote(lines: readonly QuoteLine[]): void {
    this.items.update((items) =>
      items.map((i) => {
        const line = quoteLineFor(i, lines);
        return line ? { ...i, price_paise: line.unit_price_paise, name: line.name, image_url: line.image_url } : i;
      }),
    );
  }

  clear(): void {
    this.items.set([]);
  }

  has(productId: number, colorId?: number | null, personalizationText?: string | null): boolean {
    return this.items().some(
      (i) =>
        i.product_id === productId
        && (colorId === undefined || i.color_id === colorId)
        && (personalizationText === undefined || i.personalization_text === personalizationText),
    );
  }

  private load(): CartItem[] {
    const raw = safeStorage.get<unknown>(KEY, []);
    if (!Array.isArray(raw)) return [];
    return raw
      .filter(
        (i): i is CartItem =>
          !!i &&
          Number.isInteger((i as CartItem).product_id) &&
          Number.isInteger((i as CartItem).quantity) &&
          typeof (i as CartItem).name === 'string',
      )
      .map((i) => ({
        ...i,
        color_id: i.color_id ?? null,
        color_name: i.color_name ?? null,
        personalization_text: i.personalization_text ?? null,
        quantity: Math.max(1, Math.min(MAX_QTY, i.quantity)),
      }))
      .slice(0, MAX_LINES);
  }
}
