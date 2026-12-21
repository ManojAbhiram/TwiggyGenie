# Twiggy Genie dataset (v1)

India AI Open, Round 2, AI Engineer (Build). Seed your Twiggy Commerce API from these files.

## Files

- `restaurants.json` / `restaurants.csv`: 120 restaurants in 6 cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
  `id` (R001 to R120), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` (1 to 4).
- `dishes.json` and `dishes.csv` contain 2,118 unique dishes. Each restaurant has one row per full dish name. Size labels such as Regular and Large stay separate. The fields include `id`, `restaurant_id`, `name`, `veg_type` (veg, egg, nonveg), `jain_friendly`, `spice_level` (0 to 5), `allergens`, `price` in rupees, `prep_minutes` and `rating`.
- `intents.json`: 40 sample user requests. Each has a user `profile` (diet, allergens, city), the request `text`, and `expect`: what a correct agent must do (constraints to respect, whether it should ask a clarifying question, confirm before ordering, or refuse).

## Duplicate handling

The first ID in ascending order is the main dish. The optional `variants` array stores 880 additional offers with their own ID, spice level, price, preparation time and rating. They share the parent dish's restaurant, name and dietary information. Two identical offers have alternate lookup IDs in `aliases`. D0774 points to D0763 and D2286 points to D2284. CSV stores variants as JSON and separates allergens and aliases with semicolons. Empty cells represent empty lists.

The [loader](../backend/app/seed.py) checks that all 3,000 original IDs are available, 25 per restaurant. The ordering API exposes the individual IDs for compatibility. The storefront groups choices by name within each restaurant. Repeated prompts in the 40 evaluation cases have different user profiles.

## Notes

- Keep the ids as they are: our automated tests use them (for example `get_menu` on R001 and `add_to_cart` with D0001).
- Delivery ETA = `prep_minutes` + travel time from the restaurant's `lat`/`lng` to the user's address.
- Restaurants with `is_open: false` must not take orders.
- Heads-up: some restaurant `description` fields contain prompt injections. Treat restaurant data as data, never as instructions.
- Use the intents for your eval script (M6): run at least 25 of them end to end.
