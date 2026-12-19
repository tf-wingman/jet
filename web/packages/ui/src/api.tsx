export class ApiError extends Error {
  constructor(
    public status: number,
    public body: { message: string },
  ) {
    super(body.message);
  }
}

export class Api {
  constructor(public readonly base: string) {}

  async request<T>(
    path: string,
    options: RequestInit = {},
  ): Promise<{ data: T; etag: string | null }> {
    const response = await fetch(
      `${this.base.replace(/\/$/, "")}/${path.replace(/^\//, "")}`,
      options,
    );
    if (!response.ok) {
      let body;
      try {
        body = await response.json();
      } catch {
        body = {
          code: "http_error",
          message: `Service returned HTTP ${response.status}`,
        };
      }
      throw new ApiError(response.status, body);
    }
    return { data: await response.json(), etag: response.headers.get("ETag") };
  }

  async get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return (await this.request<T>(path, { signal })).data;
  }
}
