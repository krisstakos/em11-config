"""Draws the 3D mouse with OpenGL. Knows nothing about GTK, so it can also run off-screen."""
import json
import math
import struct
import zlib
from ctypes import c_ubyte
from pathlib import Path

from . import gl

MODEL = Path(__file__).with_name("mouse.model")
CENTER = (228.0, 326.0, 82.0)  # what the camera looks at
FIELD_OF_VIEW = math.radians(24)
SUPERSAMPLE = 2
NOTHING = 255

VERTEX = """
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in float a_part;
layout(location = 3) in float a_satin;
uniform mat4 u_matrix;
out vec3 v_pos;
out vec3 v_normal;
flat out int v_part;
out float v_satin;
out float v_open;
void main() {
    v_pos = a_pos * 65535.0 / 64.0 - vec3(0.0, 0.0, 16.0);
    v_normal = a_normal;
    int packed_part = int(a_part + 0.5);   // part in 2 bits, openness in the other 6
    v_part = packed_part & 3;
    v_open = float(packed_part >> 2) / 63.0;
    v_satin = a_satin * 32767.0 / 256.0;
    gl_Position = u_matrix * vec4(v_pos, 1.0);
}
"""

FRAGMENT = """
in vec3 v_pos;
in vec3 v_normal;
flat in int v_part;
in float v_satin, v_open;
out vec4 o_color;
uniform sampler2D u_fingers, u_side;
uniform vec4 u_fingers_rect, u_side_rect;
uniform vec3 u_eye, u_accent, u_wheel_center, u_wheel_up, u_dial;
uniform int u_hot, u_pick;
uniform float u_glow, u_tall;

const float REACH = 16.0;

vec4 outline(sampler2D tex, vec4 rect, vec2 p) {   // signed distances, positive inside
    vec2 uv = (p - rect.xy) / rect.zw;
    if (any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) return vec4(-REACH);
    return (texture(tex, uv) * 2.0 - 1.0) * REACH;
}
float true_distance(float d, vec3 n, vec3 p) {   // undo stretching where the surface is steep
    vec3 dx = dFdx(p), dy = dFdy(p);
    vec3 r1 = cross(dy, n), r2 = cross(n, dx);
    float det = dot(dx, r1);
    float slope = length(dFdx(d) * r1 + dFdy(d) * r2) / max(abs(det), 1e-6);
    return abs(d) > REACH - 0.5 ? d : d / clamp(slope, 0.3, 1.0);
}
float panel(float d) {   // a slightly raised panel with a groove around it
    return smoothstep(0.0, 2.6, d) * 0.9 - (1.0 - smoothstep(0.5, 1.5, abs(d))) * 1.3;
}
float groove(float d) { return 1.0 - smoothstep(0.6, 1.5, abs(d)); }

vec3 bump(vec3 n, vec3 p, float h) {   // tilt the normal along a height field
    vec3 dx = dFdx(p), dy = dFdy(p);
    vec3 r1 = cross(dy, n), r2 = cross(n, dx);
    float det = dot(dx, r1);
    vec3 g = sign(det) * (dFdx(h) * r1 + dFdy(h) * r2);
    return normalize(abs(det) * n - g);
}
vec3 light(vec3 n, vec3 v, vec3 base, float gloss, float metal, vec3 dir, vec3 color) {
    vec3 h = normalize(dir + v);
    float d = max(dot(n, dir), 0.0);
    float s = pow(max(dot(n, h), 0.0), gloss) * (gloss + 8.0) / 60.0;
    return color * (base * (1.0 - metal * 0.6) * d + mix(vec3(0.018), base, metal) * s * d);
}

void main() {
    vec3 n = normalize(v_normal);
    vec3 v = normalize(u_eye - v_pos);
    float height = v_pos.z / u_tall;   // in the stretched units of the drawing
    vec4 fingers = vec4(-REACH), side = vec4(-REACH);
    float dial = -REACH, strip = -REACH;
    if (v_part == 0) {
        if (n.x > -0.4 && v_pos.x > 186.0)
            fingers = outline(u_fingers, u_fingers_rect, v_pos.yz);
        if (n.z > 0.02)
            dial = 11.0 - distance(v_pos, u_dial);
        if (n.x < 0.4 && v_pos.x < 176.0)
            side = outline(u_side, u_side_rect, vec2(height + 404.0, v_pos.y));
        strip = v_satin;
    }
    for (int i = 0; i < 4; i++) {
        fingers[i] = true_distance(fingers[i], n, v_pos);
        side[i] = true_distance(side[i], n, v_pos);
    }
    strip = true_distance(strip, n, v_pos);
    fingers = min(fingers, vec4(-strip));   // the crease ends the buttons
    // The glossy inset by the thumb wheel wraps over the edge of the wing, up to this line
    float inset = min(side.z, 149.0 + 15.0 * smoothstep(215.0, 285.0, v_pos.y) - v_pos.x);

    int slot = 255;
    if (v_part == 1) slot = 2;
    else if (v_part == 2) slot = dot(v_pos - u_wheel_center, u_wheel_up) > 0.0 ? 12 : 13;
    else if (side.x > 0.0) slot = 4;
    else if (side.y > 0.0) slot = 3;
    else if (fingers.z > 0.0) slot = 5;
    else if (fingers.x > 0.0) slot = 0;
    else if (fingers.y > 0.0) slot = 1;
    if (u_pick == 1) { o_color = vec4(float(slot) / 255.0, 0.0, 0.0, 1.0); return; }

    vec3 base = vec3(0.0075, 0.0077, 0.0082);
    float gloss = 20.0, metal = 0.0, h = 0.0, seam = 0.0;
    if (v_part == 0) {
        float buttons = max(fingers.x, fingers.y);
        h += (panel(fingers.x) + panel(fingers.y)) * smoothstep(0.5, -0.5, fingers.z) + panel(fingers.z) * 1.6;
        h += (panel(side.x) + panel(side.y)) * 1.8 + panel(dial) * 0.8;
        // Behind the DPI button the two buttons are one piece: no groove there
        float joined = smoothstep(226.0, 232.0, v_pos.y) * step(0.0, max(fingers.x, fingers.y) + 0.9)
                     * step(-2.5, min(fingers.x, fingers.y));
        seam = max(groove(fingers.x), groove(fingers.y)) * smoothstep(0.5, -0.5, fingers.z) * (1.0 - joined);
        seam = max(seam, max(groove(fingers.z), groove(strip) * 0.8));
        seam = max(seam, max(max(groove(side.x), groove(side.y)), groove(dial)));
        base = mix(base, vec3(0.0085, 0.0087, 0.0092), smoothstep(-0.5, 0.5, strip));
        // The buttons stand proud of the panel, with a dark gap along the crease
        float gap = smoothstep(-0.8, 0.2, strip) * (1.0 - smoothstep(2.0, 3.2, strip))
                  * (1.0 - smoothstep(246.0, 254.0, v_pos.y));
        seam = max(seam, gap);
        float black = max(smoothstep(-0.4, 0.4, max(inset, dial)), smoothstep(-0.4, 0.4, fingers.w));
        base = mix(base, vec3(0.003), black);
        gloss = mix(gloss, 60.0, black);
        seam = max(seam, groove(inset) * 0.7);
        if (buttons > 0.0) { base = vec3(0.0095, 0.0098, 0.0105); gloss = 34.0; }
        // Grip ridges: steps that follow the height around the flared back
        float z = height / 6.6;
        float grip = smoothstep(14.0, 19.0, height) * (1.0 - smoothstep(60.0, 100.0, height))
                   * smoothstep(325.0, 420.0, v_pos.y + 45.0 * smoothstep(215.0, 290.0, v_pos.x));
        h += 0.75 * sin(z * 6.2832) * grip * (1.0 - smoothstep(0.25, 0.6, fwidth(z)));
        seam = max(seam, groove(height - 12.5) * 0.7 * (1.0 - smoothstep(0.5, 0.8, n.z)));
        if (max(fingers.z, max(side.x, side.y)) > 0.0) { base = vec3(0.56, 0.115, 0.008); gloss = 40.0; }
    } else {
        bool tread = v_satin > 0.0;
        base = tread ? vec3(0.23, 0.235, 0.245) : vec3(0.02); gloss = 60.0; metal = tread ? 0.85 : 0.0;
    }
    n = bump(n, v_pos, h);

    vec3 c = base * mix(vec3(0.10, 0.10, 0.12), vec3(0.32, 0.35, 0.41), n.z * 0.5 + 0.5);
    c += light(n, v, base, gloss, metal, normalize(vec3(-0.55, 0.45, 0.85)), vec3(2.2, 2.15, 2.05));
    c += light(n, v, base, gloss, metal, normalize(vec3(0.85, -0.25, 0.55)), vec3(0.80, 0.85, 0.95));
    c += light(n, v, base, gloss, metal, normalize(vec3(-0.75, -0.65, 0.15)), vec3(0.50, 0.53, 0.60));
    // Reflections of two large soft lamps, for the sheen on the plastic and the metal
    vec3 r = reflect(-v, n);
    float lamps = 1.5 * smoothstep(0.45, 0.98, dot(r, normalize(vec3(-0.30, 0.25, 1.0))))
                + 1.1 * smoothstep(0.55, 0.98, dot(r, normalize(vec3(0.95, 0.10, 0.45))))
                + 0.5 * smoothstep(0.50, 0.98, dot(r, normalize(vec3(-0.95, 0.35, 0.25))));
    c += lamps * mix(vec3(0.030 + 0.012 * step(30.0, gloss)), base * 1.3, metal);
    // Light catches on the edges: the crease along the top and the rim of the thumb wing
    if (v_part == 0) c += vec3(0.040, 0.041, 0.044) * exp(-pow(strip - 3.6, 2.0) / 3.0) * max(n.z + 0.25, 0.0) * (1.0 - seam);
    float open = mix(0.10, 1.0, v_open);
    c *= open;
    float rim = open * pow(1.0 - max(dot(n, v), 0.0), 3.5);
    c += vec3(0.12, 0.13, 0.155) * rim;
    c *= 1.0 - seam * 0.82;
    c *= mix(0.45, 1.0, smoothstep(-6.0, 34.0, v_pos.z));   // darker near the desk

    if (slot == u_hot && slot != 255)
        c = mix(c, pow(u_accent, vec3(2.2)) * (0.5 + 1.0 * max(dot(n, v), 0.0)), 0.85 * u_glow);
    c = c / (c + 1.0) * 1.35;
    o_color = vec4(pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)), 1.0);
}
"""

SHADOW_VERTEX = """
uniform mat4 u_matrix;
out vec2 v_uv;
void main() {
    v_uv = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0;
    gl_Position = u_matrix * vec4(226.0 + v_uv.x * 190.0, 325.0 + v_uv.y * 290.0, -3.0, 1.0);
}
"""
SHADOW_FRAGMENT = """
in vec2 v_uv;
out vec4 o_color;
uniform float u_strength;
void main() {
    float a = smoothstep(1.0, 0.25, length(v_uv));
    o_color = vec4(0.0, 0.0, 0.0, a * a * u_strength);
}
"""
COPY_VERTEX = """
out vec2 v_uv;
void main() {
    v_uv = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    gl_Position = vec4(v_uv * 2.0 - 1.0, 0.0, 1.0);
}
"""
COPY_FRAGMENT = """
in vec2 v_uv;
out vec4 o_color;
uniform sampler2D u_image;
void main() { o_color = texture(u_image, v_uv); }
"""
TRIANGLE_STRIP = 5


# --------------------------------------------------------------- camera

def multiply(a, b):
    """a * b for column-major 4x4 matrices."""
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


class Camera:
    """Orbits the mouse. yaw 0 looks from the wrist, 90 from the right; pitch 90 from above."""

    def __init__(self, yaw=-16.0, pitch=62.0, zoom=1.0):
        self.yaw, self.pitch, self.zoom = yaw, pitch, zoom

    def offset(self):
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        return (math.sin(yaw) * math.cos(pitch), math.cos(yaw) * math.cos(pitch), math.sin(pitch))

    def eye(self, aspect):
        # Far enough for the whole mouse to fit at any angle
        distance = 232 / math.sin(FIELD_OF_VIEW / 2) / min(1.0, aspect) / self.zoom
        return tuple(c + o * distance for c, o in zip(CENTER, self.offset()))

    def matrix(self, aspect):
        eye = self.eye(aspect)
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        # The drawing's y axis points at the wrist, which makes (x, y, z) left-handed.
        right = (math.cos(yaw), -math.sin(yaw), 0.0)
        back = self.offset()
        up = (-math.sin(yaw) * math.sin(pitch), -math.cos(yaw) * math.sin(pitch), math.cos(pitch))
        view = []
        for column in range(3):
            view += [right[column], up[column], back[column], 0.0]
        view += [-sum(a * e for a, e in zip(axis, eye)) for axis in (right, up, back)] + [1.0]
        f = 1 / math.tan(FIELD_OF_VIEW / 2)
        near, far = 200.0, 9000.0
        projection = [f / aspect, 0, 0, 0, 0, f, 0, 0,
                      0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]
        return multiply(projection, view)


def project(matrix, p, width, height):
    """Model point to widget pixels."""
    x, y, _, w = (sum(matrix[c * 4 + r] * v for c, v in enumerate((*p, 1.0))) for r in range(4))
    return (x / w * 0.5 + 0.5) * width, (0.5 - y / w * 0.5) * height


def view_of(normal):
    """Yaw and pitch that look at a surface facing `normal`, kept near a natural angle."""
    # Leaning towards the wrist side keeps the mouse the way you see it on the desk.
    yaw = math.degrees(math.atan2(normal[0], max(normal[1], 0.0) + 0.45))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, normal[2]))))
    return yaw, max(24.0, min(60.0, pitch))


# ---------------------------------------------------------------- model

class Model:
    def __init__(self, path=MODEL):
        blob = Path(path).read_bytes()
        if blob[:4] != b"EM11":
            raise ValueError("not a mouse model")
        size, = struct.unpack("<I", blob[4:8])
        self.info = json.loads(blob[8:8 + size])
        data = zlib.decompress(blob[8 + size:])
        sizes = [self.info["vertices"] * 12, self.info["indices"] * 4,
                 self.info["fingers"][2] * self.info["fingers"][3] * 4,
                 self.info["side"][2] * self.info["side"][3] * 4]
        chunks, at = [], 0
        for n in sizes:
            chunks.append(data[at:at + n])
            at += n
        self.vertices, self.indices, self.fingers, self.side = chunks
        self.anchors = {int(k): (v[:3], v[3:]) for k, v in self.info["anchors"].items()}


class Target:
    """A framebuffer with colour and depth."""

    def __init__(self, width, height):
        self.size = (width, height)
        self.texture, self.depth, self.fbo = (gl.gen("Textures"), gl.gen("Renderbuffers"),
                                              gl.gen("Framebuffers"))
        gl.BindTexture(gl.TEXTURE_2D, self.texture)
        gl.TexImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, None)
        texture_settings()
        gl.BindRenderbuffer(gl.RENDERBUFFER, self.depth)
        gl.RenderbufferStorage(gl.RENDERBUFFER, gl.DEPTH24, width, height)
        gl.BindFramebuffer(gl.FRAMEBUFFER, self.fbo)
        gl.FramebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT, gl.TEXTURE_2D, self.texture, 0)
        gl.FramebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, self.depth)
        if gl.CheckFramebufferStatus(gl.FRAMEBUFFER) != gl.COMPLETE:
            raise gl.GLError("incomplete framebuffer")

    def delete(self):
        gl.delete("Framebuffers", self.fbo)
        gl.delete("Renderbuffers", self.depth)
        gl.delete("Textures", self.texture)


def texture_settings():
    for name, value in ((0x2801, gl.LINEAR), (0x2800, gl.LINEAR), (0x2802, gl.CLAMP), (0x2803, gl.CLAMP)):
        gl.TexParameteri(gl.TEXTURE_2D, name, value)


class Renderer:
    """Create and use with the OpenGL context current."""

    def __init__(self, model):
        self.model = model
        self.program = gl.program(VERTEX, FRAGMENT)
        self.uniforms = gl.Uniforms(self.program)
        self.shadow = gl.program(SHADOW_VERTEX, SHADOW_FRAGMENT)
        self.shadow_uniforms = gl.Uniforms(self.shadow)
        self.copy = gl.program(COPY_VERTEX, COPY_FRAGMENT)
        self.copy_uniforms = gl.Uniforms(self.copy)
        self.vao, self.empty_vao = gl.gen("VertexArrays"), gl.gen("VertexArrays")
        gl.BindVertexArray(self.vao)
        for kind, data in ((gl.ARRAY_BUFFER, model.vertices), (gl.ELEMENT_BUFFER, model.indices)):
            gl.BindBuffer(kind, gl.gen("Buffers"))
            gl.BufferData(kind, len(data), data, gl.STATIC_DRAW)
        for place, count, kind, normalized, offset in ((0, 3, gl.UNSIGNED_SHORT, 1, 0),
                                                       (1, 3, gl.BYTE, 1, 8),
                                                       (2, 1, gl.UNSIGNED_BYTE, 0, 11),
                                                       (3, 1, gl.SHORT, 1, 6)):
            gl.VertexAttribPointer(place, count, kind, normalized, 12, offset)
            gl.EnableVertexAttribArray(place)
        gl.BindVertexArray(0)
        self.textures = []
        for name, pixels in (("fingers", model.fingers), ("side", model.side)):
            texture = gl.gen("Textures")
            gl.BindTexture(gl.TEXTURE_2D, texture)
            gl.TexImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, *model.info[name][2:], 0, gl.RGBA,
                          gl.UNSIGNED_BYTE, pixels)
            texture_settings()
            self.textures.append(texture)
        self.target = None
        self.picker = Target(1, 1)

    def _mesh(self, matrix, eye, pick, hot=NOTHING, glow=0.0, accent=(0.2, 0.5, 0.9)):
        gl.Enable(gl.DEPTH_TEST)
        gl.Disable(gl.BLEND)
        gl.Disable(gl.CULL_FACE)
        gl.UseProgram(self.program)
        for unit, texture in enumerate(self.textures):
            gl.ActiveTexture(gl.TEXTURE0 + unit)
            gl.BindTexture(gl.TEXTURE_2D, texture)
        info = self.model.info
        self.uniforms.set(
            u_matrix=matrix, u_eye=eye, u_fingers=0, u_side=1, u_pick=int(pick), u_hot=hot,
            u_glow=float(glow), u_tall=float(info["tall"]), u_accent=accent,
            u_fingers_rect=tuple(map(float, info["fingers"])), u_side_rect=tuple(map(float, info["side"])),
            u_dial=tuple(info["dial"]),
            u_wheel_center=tuple(info["thumb_wheel"][:3]), u_wheel_up=tuple(info["thumb_wheel"][3:]))
        gl.BindVertexArray(self.vao)
        gl.DrawElements(gl.TRIANGLES, info["indices"], gl.UNSIGNED_INT, None)
        gl.BindVertexArray(0)

    def draw(self, width, height, camera, hot=NOTHING, glow=0.0, accent=(0.2, 0.5, 0.9),
             shadow=0.5):
        """Draw into the framebuffer that is bound now."""
        screen = gl.get_int(gl.FRAMEBUFFER_BINDING)
        limit = gl.get_int(gl.MAX_TEXTURE_SIZE)
        size = tuple(min(limit, n * SUPERSAMPLE) for n in (width, height))
        if self.target is None or self.target.size != size:
            if self.target:
                self.target.delete()
            self.target = Target(*size)
        aspect = width / height
        matrix, eye = camera.matrix(aspect), camera.eye(aspect)
        gl.BindFramebuffer(gl.FRAMEBUFFER, self.target.fbo)
        gl.Disable(gl.SCISSOR_TEST)
        gl.Viewport(0, 0, *size)
        gl.DepthMask(1)
        gl.ClearColor(0, 0, 0, 0)
        gl.Clear(gl.COLOR_BIT | gl.DEPTH_BIT)
        gl.Disable(gl.DEPTH_TEST)
        gl.UseProgram(self.shadow)
        self.shadow_uniforms.set(u_matrix=matrix, u_strength=float(shadow))
        gl.BindVertexArray(self.empty_vao)
        gl.DrawArrays(TRIANGLE_STRIP, 0, 4)
        self._mesh(matrix, eye, False, hot, glow, accent)

        gl.BindFramebuffer(gl.FRAMEBUFFER, screen)
        gl.Viewport(0, 0, width, height)
        gl.Clear(gl.COLOR_BIT | gl.DEPTH_BIT)
        gl.Disable(gl.DEPTH_TEST)
        gl.UseProgram(self.copy)
        gl.ActiveTexture(gl.TEXTURE0)
        gl.BindTexture(gl.TEXTURE_2D, self.target.texture)
        self.copy_uniforms.set(u_image=0)
        gl.BindVertexArray(self.empty_vao)
        gl.DrawArrays(TRIANGLE_STRIP, 0, 4)
        gl.BindVertexArray(0)

    def pick(self, width, height, camera, x, y):
        """Slot of the button under a pixel, or NOTHING. Draws just that pixel."""
        screen = gl.get_int(gl.FRAMEBUFFER_BINDING)
        aspect = width / height
        px, py = 2 * (x + 0.5) / width - 1, 1 - 2 * (y + 0.5) / height
        zoom = [width, 0, 0, 0, 0, height, 0, 0, 0, 0, 1, 0, -px * width, -py * height, 0, 1]
        matrix = multiply(zoom, camera.matrix(aspect))
        gl.BindFramebuffer(gl.FRAMEBUFFER, self.picker.fbo)
        gl.Viewport(0, 0, 1, 1)
        gl.Disable(gl.SCISSOR_TEST)
        gl.DepthMask(1)
        gl.ClearColor(1, 1, 1, 1)
        gl.Clear(gl.COLOR_BIT | gl.DEPTH_BIT)
        self._mesh(matrix, camera.eye(aspect), True)
        pixel = (c_ubyte * 4)()
        gl.ReadPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel)
        gl.BindFramebuffer(gl.FRAMEBUFFER, screen)
        return pixel[0]
