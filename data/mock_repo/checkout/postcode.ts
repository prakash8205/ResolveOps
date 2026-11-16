// Address step validation
export const POSTCODE_PATTERN = /^[0-9]{5}$/;   // applied to every country
export function validPostcode(value: string): boolean {
  return POSTCODE_PATTERN.test(value.trim());
}
