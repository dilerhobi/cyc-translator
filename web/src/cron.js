import { WorkerEntrypoint } from "cloudflare:workers";
import { reconcile, purge } from "./jobs.js";

// cron-hub bu giriş noktasını service binding ile çağırır (kendi cron tetikleyicimiz yok: Free planda 5 sınırı).
// Hata olursa fırlat: cron-hub yeniden dener ve uyarır.
export class Cron extends WorkerEntrypoint {
  async reconcile() { return reconcile(this.env); }
  async purge() { return purge(this.env); }
}
