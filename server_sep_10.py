import asyncio
from aiocoap import resource, Context, Message
from aiocoap.numbers.codes import Code

class HelloWorldResource(resource.Resource):
    async def render_get(self, request):
        print("[Server] GET 요청 수신")
        return Message(payload=b"pong!")

    async def render_post(self, request):
        print("[Server] POST 요청 수신:", request.payload)
        return Message(code=Code.CHANGED, payload=b"POST received")

async def main():
    root = resource.Site()
    root.add_resource(['ping'], HelloWorldResource())
    root.add_resource(['anno'], HelloWorldResource())
    # simplesocketserver (common on Windows) cannot bind to 0.0.0.0 — use a concrete IP.
    await Context.create_server_context(root, bind=('192.168.0.241', 5683))

    print("CoAP 서버 시작됨")
    await asyncio.get_running_loop().create_future()  # 서버 계속 실행

if __name__ == "__main__":
    asyncio.run(main())
