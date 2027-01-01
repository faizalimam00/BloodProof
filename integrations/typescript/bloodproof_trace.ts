/** Explicit observation recorder; caller decides where to persist the document. */
export type Event = { name: string; entity: string; value: number };
export type Rule = {
  id: string;
  kind: "at_most" | "requires_prior" | "requires_after" | "forbid" | "value_min" | "value_max";
  event: string;
  other?: string;
  limit?: number;
};
export class Trace {
  private events: Event[] = [];
  emit(name: string, entity: string, value = 0): void {
    if (typeof name !== "string" || !name || typeof entity !== "string" || !entity) throw new Error("nonempty name and entity required");
    if (!Number.isSafeInteger(value)) throw new Error("value must be a safe integer");
    if (this.events.length >= 10000) throw new Error("observation limit exceeded");
    this.events.push({name, entity, value});
  }
  document(rules: Rule[], complete: boolean) {
    if (typeof complete !== "boolean") throw new Error("explicit completeness required");
    return {schema: 1, complete, rules: rules.map(r => ({...r})), events: this.events.map(e => ({...e}))};
  }
}
