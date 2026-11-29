import type { QuoteLine } from '../api/models';
import { quoteLineFor } from './cart.service';

describe('quoteLineFor', () => {
  const quoteLine: QuoteLine = {
    product_id: 7,
    color_id: 3,
    color_name: 'Tan',
    personalization_text: 'Ravi',
    name: 'Leather Bag',
    slug: 'leather-bag',
    image_url: null,
    unit_price_paise: 399900,
    personalization_fee_paise: 19900,
    quantity: 1,
    line_total_paise: 419800,
    gst_rate_percent: 5,
    gst_paise: 20990,
    available_quantity: 5,
    issue: null,
  };

  it('matches a single-color quote when the cart has no explicit color ID', () => {
    const item = { product_id: 7, color_id: null, personalization_text: 'Ravi' };
    expect(quoteLineFor(item, [quoteLine])).toBe(quoteLine);
  });

  it('does not match another personalization choice as a fallback', () => {
    const item = { product_id: 7, color_id: null, personalization_text: 'Amma' };
    expect(quoteLineFor(item, [quoteLine])).toBeUndefined();
  });
});
