import { Component, inject, signal } from '@angular/core';
import {
  AbstractControl,
  FormArray,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { AdminApi } from '../../core/api.service';
import { applyServerErrors, FieldError, toApiError } from '../../core/errors';
import { paiseToRupees, rupeesToPaise } from '../../core/format';
import { GstSlab, StoreSettings } from '../../core/models';
import { ToastService } from '../../core/ui.service';
import { intRange, PATTERNS, rupees } from '../../core/validators';
import { DatePipe } from '../../shared/pipes';
import { FieldComponent, PageHeader, StateComponent } from '../../shared/ui';

function giftRange(g: unknown): ValidationErrors | null {
  const group = g as FormGroup;
  const min = rupeesToPaise(group.get('gift_card_min')?.value);
  const max = rupeesToPaise(group.get('gift_card_max')?.value);
  const ctrl = group.get('gift_card_max');
  if (!ctrl) return null;
  const has = !!ctrl.errors?.['range'];
  if (min !== null && max !== null && max < min) {
    if (!has) ctrl.setErrors({ ...(ctrl.errors ?? {}), range: 'Maximum must be at least the minimum.' });
  } else if (has) {
    const { range: _, ...rest } = ctrl.errors ?? {};
    ctrl.setErrors(Object.keys(rest).length ? rest : null);
  }
  return null;
}

function walletTierRanges(g: unknown): ValidationErrors | null {
  const group = g as FormGroup;
  const first = rupeesToPaise(group.get('wallet_tier_1_limit')?.value);
  const second = rupeesToPaise(group.get('wallet_tier_2_limit')?.value);
  const third = rupeesToPaise(group.get('wallet_tier_3_limit')?.value);
  return first !== null && second !== null && third !== null && first < second && second < third
    ? null
    : { walletTierRanges: 'Reward tier limits must be strictly increasing.' };
}

type GstSlabForm = FormGroup<{
  max_price: FormControl<string>;
  rate_percent: FormControl<string>;
}>;

function gstSlabRanges(control: AbstractControl): ValidationErrors | null {
  const slabs = control as FormArray<GstSlabForm>;
  if (!slabs.length) return { gstSlabs: 'Add at least one GST price range.' };
  let previousMax = 0;
  for (const [index, slab] of slabs.controls.entries()) {
    const rawMax = slab.controls.max_price.value.trim();
    const maximum = rupeesToPaise(rawMax);
    const isLast = index === slabs.length - 1;
    if (isLast) {
      if (rawMax) return { gstSlabs: 'Leave the final maximum blank so the last range covers higher prices.' };
      continue;
    }
    if (maximum === null || maximum <= previousMax) {
      return { gstSlabs: 'Enter strictly increasing maximum prices; only the final range can be open-ended.' };
    }
    previousMax = maximum;
  }
  return null;
}

const ALIASES: Record<string, string> = {
  shipping_flat_paise: 'shipping_flat',
  free_shipping_threshold_paise: 'free_shipping_threshold',
  gift_wrap_paise: 'gift_wrap',
  gift_card_min_paise: 'gift_card_min',
  gift_card_max_paise: 'gift_card_max',
  wallet_cash_value_paise: 'wallet_cash_value',
  wallet_tier_1_limit_paise: 'wallet_tier_1_limit',
  wallet_tier_2_limit_paise: 'wallet_tier_2_limit',
  wallet_tier_3_limit_paise: 'wallet_tier_3_limit',
};

@Component({
  selector: 'app-settings',
  imports: [ReactiveFormsModule, PageHeader, StateComponent, FieldComponent, DatePipe],
  templateUrl: './settings.html',
})
export class SettingsPage {
  private readonly api = inject(AdminApi);
  private readonly toast = inject(ToastService);

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly saving = signal(false);
  protected readonly formError = signal<string | null>(null);
  protected readonly unmatched = signal<FieldError[]>([]);
  protected readonly updatedAt = signal<string | null>(null);
  private homeMedia: Record<string, string> = {};

  private gstSlabForm(slab: GstSlab): GstSlabForm {
    return new FormGroup({
      max_price: new FormControl(
        slab.max_price_paise === null ? '' : paiseToRupees(slab.max_price_paise),
        { nonNullable: true, validators: [rupees({ min: 0.01 })] },
      ),
      rate_percent: new FormControl(String(slab.rate_percent), {
        nonNullable: true,
        validators: intRange(0, 100),
      }),
    });
  }

  protected readonly form = new FormGroup(
    {
      wallet_max_redeem_percent: new FormControl('', { nonNullable: true, validators: intRange(0, 100) }),
      wallet_cash_value: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 1 })] }),
      wallet_tier_1_limit: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 1 })] }),
      wallet_tier_2_limit: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 1 })] }),
      wallet_tier_3_limit: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 1 })] }),
      wallet_tier_1_percent: new FormControl('', { nonNullable: true, validators: intRange(0, 50) }),
      wallet_tier_2_percent: new FormControl('', { nonNullable: true, validators: intRange(0, 50) }),
      wallet_tier_3_percent: new FormControl('', { nonNullable: true, validators: intRange(0, 50) }),
      wallet_tier_4_percent: new FormControl('', { nonNullable: true, validators: intRange(0, 50) }),
      shipping_flat: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 0 })] }),
      free_shipping_threshold: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 0 })] }),
      gift_wrap: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 0 })] }),
      personalization_fee: new FormControl('', { nonNullable: true, validators: [rupees({ required: true, min: 0 })] }),
      gst_slabs: new FormArray<GstSlabForm>([], { validators: [gstSlabRanges] }),
      gift_card_min: new FormControl('', { nonNullable: true, validators: [rupees({ required: true })] }),
      gift_card_max: new FormControl('', { nonNullable: true, validators: [rupees({ required: true })] }),
      gift_card_validity_days: new FormControl('', { nonNullable: true, validators: intRange(30, 1825) }),
      support_email: new FormControl('', {
        nonNullable: true,
        validators: [Validators.required, Validators.maxLength(254), Validators.pattern(PATTERNS.email)],
      }),
      support_phone: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.pattern(PATTERNS.phone)] }),
      header_text_1: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.minLength(2)] }),
      header_text_2: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.minLength(2)] }),
      customization_marquee_text: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.minLength(2)] }),
    },
    { validators: [giftRange, walletTierRanges] },
  );

  constructor() {
    void this.load();
  }

  protected async load(): Promise<void> {
    this.loading.set(true);
    this.error.set(null);
    try {
      this.patch(await firstValueFrom(this.api.settings()));
    } catch (err) {
      this.error.set(toApiError(err).message);
    } finally {
      this.loading.set(false);
    }
  }

  private patch(s: StoreSettings): void {
    this.homeMedia = s.home_media ?? {};
    this.form.reset({
      wallet_max_redeem_percent: String(s.wallet_max_redeem_percent),
      wallet_cash_value: paiseToRupees(s.wallet_cash_value_paise),
      wallet_tier_1_limit: paiseToRupees(s.wallet_tier_1_limit_paise),
      wallet_tier_2_limit: paiseToRupees(s.wallet_tier_2_limit_paise),
      wallet_tier_3_limit: paiseToRupees(s.wallet_tier_3_limit_paise),
      wallet_tier_1_percent: String(s.wallet_tier_1_percent),
      wallet_tier_2_percent: String(s.wallet_tier_2_percent),
      wallet_tier_3_percent: String(s.wallet_tier_3_percent),
      wallet_tier_4_percent: String(s.wallet_tier_4_percent),
      shipping_flat: paiseToRupees(s.shipping_flat_paise),
      free_shipping_threshold: paiseToRupees(s.free_shipping_threshold_paise),
      gift_wrap: paiseToRupees(s.gift_wrap_paise),
      personalization_fee: paiseToRupees(s.personalization_fee_paise),
      gift_card_min: paiseToRupees(s.gift_card_min_paise),
      gift_card_max: paiseToRupees(s.gift_card_max_paise),
      gift_card_validity_days: String(s.gift_card_validity_days),
      support_email: s.support_email,
      support_phone: s.support_phone,
      header_text_1: s.header_text_1.split(/\r?\n/, 1)[0] ?? '',
      header_text_2: s.header_text_2.split(/\r?\n/, 1)[0] ?? '',
      customization_marquee_text: s.customization_marquee_text,
    });
    const gstSlabs = this.form.controls.gst_slabs;
    gstSlabs.clear();
    for (const slab of s.gst_slabs) gstSlabs.push(this.gstSlabForm(slab));
    this.form.markAsPristine();
    this.form.markAsUntouched();
    this.updatedAt.set(s.updated_at ?? null);
  }

  protected addGstSlab(): void {
    const slabs = this.form.controls.gst_slabs;
    if (slabs.length >= 20) return;
    slabs.push(this.gstSlabForm({ max_price_paise: null, rate_percent: 0 }));
    this.form.markAsDirty();
  }

  protected removeGstSlab(index: number): void {
    const slabs = this.form.controls.gst_slabs;
    if (slabs.length <= 1) return;
    slabs.removeAt(index);
    this.form.markAsDirty();
  }

  protected gstBandLabel(index: number): string {
    const slabs = this.form.controls.gst_slabs.controls;
    const currentMax = slabs[index]?.controls.max_price.value.trim();
    if (index === 0) return currentMax ? `Up to ₹${currentMax}` : 'Up to maximum';
    const previousMax = slabs[index - 1]?.controls.max_price.value.trim();
    const lower = previousMax ? `Above ₹${previousMax}` : 'Above prior maximum';
    if (currentMax) return `${lower} through ₹${currentMax}`;
    return index === slabs.length - 1 ? `${lower} (no upper limit)` : `${lower} through a required maximum`;
  }

  protected gstSlabError(): string | null {
    return this.form.controls.gst_slabs.getError('gstSlabs') ?? null;
  }

  protected async save(): Promise<void> {
    this.form.markAllAsTouched();
    this.formError.set(null);
    this.unmatched.set([]);
    if (this.form.invalid) {
      this.formError.set('Please fix the highlighted fields.');
      return;
    }
    const v = this.form.getRawValue();
    const body: StoreSettings = {
      wallet_max_redeem_percent: Number(v.wallet_max_redeem_percent),
      wallet_cash_value_paise: rupeesToPaise(v.wallet_cash_value)!,
      wallet_tier_1_limit_paise: rupeesToPaise(v.wallet_tier_1_limit)!,
      wallet_tier_2_limit_paise: rupeesToPaise(v.wallet_tier_2_limit)!,
      wallet_tier_3_limit_paise: rupeesToPaise(v.wallet_tier_3_limit)!,
      wallet_tier_1_percent: Number(v.wallet_tier_1_percent),
      wallet_tier_2_percent: Number(v.wallet_tier_2_percent),
      wallet_tier_3_percent: Number(v.wallet_tier_3_percent),
      wallet_tier_4_percent: Number(v.wallet_tier_4_percent),
      shipping_flat_paise: rupeesToPaise(v.shipping_flat)!,
      free_shipping_threshold_paise: rupeesToPaise(v.free_shipping_threshold)!,
      gift_wrap_paise: rupeesToPaise(v.gift_wrap)!,
      personalization_fee_paise: rupeesToPaise(v.personalization_fee)!,
      gst_slabs: v.gst_slabs.map((slab, index) => ({
        max_price_paise: index === v.gst_slabs.length - 1 ? null : rupeesToPaise(slab.max_price),
        rate_percent: Number(slab.rate_percent),
      })),
      gift_card_min_paise: rupeesToPaise(v.gift_card_min)!,
      gift_card_max_paise: rupeesToPaise(v.gift_card_max)!,
      gift_card_validity_days: Number(v.gift_card_validity_days),
      support_email: v.support_email.trim().toLowerCase(),
      support_phone: v.support_phone.replace(/[\s\-().]/g, ''),
      header_text_1: v.header_text_1.trim(),
      header_text_2: v.header_text_2.trim(),
      customization_marquee_text: v.customization_marquee_text.trim(),
      home_media: this.homeMedia,
    };
    this.saving.set(true);
    try {
      this.patch(await firstValueFrom(this.api.saveSettings(body)));
      this.toast.success('Store settings saved.');
    } catch (err) {
      const e = toApiError(err);
      this.unmatched.set(applyServerErrors(this.form, e, ALIASES).filter((f) => f.message));
      this.formError.set(e.message);
    } finally {
      this.saving.set(false);
    }
  }
}
