// Menu prices include tax. Each array entry represents one pizza.
function pricePizza({ pizzas, knots, service } = {}) {
  const prices = {
    medium_cheese: 1200,
    large_cheese: 1600,
    medium_pepperoni: 1400,
    large_pepperoni: 1800,
    medium_garden: 1400,
    large_garden: 1800,
  };
  if (!Array.isArray(pizzas) || pizzas.length < 1 || pizzas.length > 4 ||
      !pizzas.every(p => typeof p === "string" && Object.hasOwn(prices, p)) ||
      typeof knots !== "boolean" || !["pickup", "delivery"].includes(service)) {
    return { ok: false, error: "invalid_cart" };
  }
  const pizza_cents = pizzas.reduce((sum, p) => sum + prices[p], 0);
  const knots_cents = knots ? 500 : 0;
  const delivery_cents = service === "delivery" ? 400 : 0;
  return {
    ok: true, pizza_cents, knots_cents, delivery_cents,
    total_cents: pizza_cents + knots_cents + delivery_cents,
    eta_minutes: service === "delivery" ? 40 : 20,
  };
}
