"""The few OpenGL calls the 3D view needs, through libepoxy, which GTK itself uses."""
import ctypes
from ctypes import (CFUNCTYPE, POINTER, byref, c_char_p, c_float, c_int, c_ssize_t, c_ubyte, c_uint,
                    c_void_p, create_string_buffer)

TRIANGLES, UNSIGNED_SHORT, UNSIGNED_INT = 4, 0x1403, 0x1405
UNSIGNED_BYTE, BYTE, SHORT = 0x1401, 0x1400, 0x1402
ARRAY_BUFFER, ELEMENT_BUFFER, STATIC_DRAW = 0x8892, 0x8893, 0x88E4
TEXTURE_2D, TEXTURE0, RGBA, RGBA8, LINEAR, CLAMP = 0x0DE1, 0x84C0, 0x1908, 0x8058, 0x2601, 0x812F
FRAMEBUFFER, RENDERBUFFER, DEPTH24 = 0x8D40, 0x8D41, 0x81A6
COLOR_ATTACHMENT, DEPTH_ATTACHMENT, COMPLETE = 0x8CE0, 0x8D00, 0x8CD5
DEPTH_TEST, BLEND, CULL_FACE, SCISSOR_TEST = 0x0B71, 0x0BE2, 0x0B44, 0x0C11
COLOR_BIT, DEPTH_BIT, ONE, ONE_MINUS_SRC_ALPHA = 0x4000, 0x0100, 1, 0x0303
VERTEX_SHADER, FRAGMENT_SHADER, COMPILE_STATUS, LINK_STATUS = 0x8B31, 0x8B30, 0x8B81, 0x8B82
FRAMEBUFFER_BINDING, VERSION, MAX_TEXTURE_SIZE = 0x8CA6, 0x1F02, 0x0D33

_u, _i, _f, _p = c_uint, c_int, c_float, c_void_p
_SIGNATURES = {
    "ActiveTexture": (None, _u), "AttachShader": (None, _u, _u), "BindBuffer": (None, _u, _u),
    "BindFramebuffer": (None, _u, _u), "BindRenderbuffer": (None, _u, _u),
    "BindTexture": (None, _u, _u), "BindVertexArray": (None, _u), "BlendFunc": (None, _u, _u),
    "BufferData": (None, _u, c_ssize_t, c_char_p, _u), "CheckFramebufferStatus": (_u, _u),
    "Clear": (None, _u), "ClearColor": (None, _f, _f, _f, _f), "CompileShader": (None, _u),
    "CreateProgram": (_u,), "CreateShader": (_u, _u), "DeleteShader": (None, _u),
    "DeleteFramebuffers": (None, _i, POINTER(_u)), "DeleteRenderbuffers": (None, _i, POINTER(_u)),
    "DeleteTextures": (None, _i, POINTER(_u)), "DepthMask": (None, c_ubyte),
    "Disable": (None, _u), "DrawArrays": (None, _u, _i, _i),
    "DrawElements": (None, _u, _i, _u, _p), "Enable": (None, _u),
    "EnableVertexAttribArray": (None, _u),
    "FramebufferRenderbuffer": (None, _u, _u, _u, _u),
    "FramebufferTexture2D": (None, _u, _u, _u, _u, _i),
    "GenBuffers": (None, _i, POINTER(_u)), "GenFramebuffers": (None, _i, POINTER(_u)),
    "GenRenderbuffers": (None, _i, POINTER(_u)), "GenTextures": (None, _i, POINTER(_u)),
    "GenVertexArrays": (None, _i, POINTER(_u)), "GetIntegerv": (None, _u, POINTER(_i)),
    "GetProgramInfoLog": (None, _u, _i, _p, _p), "GetProgramiv": (None, _u, _u, POINTER(_i)),
    "GetShaderInfoLog": (None, _u, _i, _p, _p), "GetShaderiv": (None, _u, _u, POINTER(_i)),
    "GetString": (c_char_p, _u), "GetUniformLocation": (_i, _u, c_char_p),
    "LinkProgram": (None, _u), "ReadPixels": (None, _i, _i, _i, _i, _u, _u, _p),
    "RenderbufferStorage": (None, _u, _u, _i, _i),
    "ShaderSource": (None, _u, _i, POINTER(c_char_p), _p),
    "TexImage2D": (None, _u, _i, _i, _i, _i, _i, _u, _u, _p), "TexParameteri": (None, _u, _u, _i),
    "Uniform1f": (None, _i, _f), "Uniform1i": (None, _i, _i), "Uniform3f": (None, _i, _f, _f, _f),
    "Uniform4f": (None, _i, _f, _f, _f, _f),
    "UniformMatrix4fv": (None, _i, _i, c_ubyte, POINTER(_f)), "UseProgram": (None, _u),
    "VertexAttribPointer": (None, _u, _i, _u, c_ubyte, _i, _p), "Viewport": (None, _i, _i, _i, _i),
}


class GLError(Exception):
    pass


_epoxy = None


def __getattr__(name):
    """gl.Clear and friends, looked up the first time they are used."""
    global _epoxy
    if name not in _SIGNATURES:
        raise AttributeError(name)
    if _epoxy is None:
        _epoxy = ctypes.CDLL("libepoxy.so.0")
    # epoxy replaces the pointer once a function is resolved, so call through the variable.
    variable = c_void_p.in_dll(_epoxy, f"epoxy_gl{name}")
    prototype = CFUNCTYPE(*_SIGNATURES[name])

    def call(*args):
        return prototype(variable.value)(*args)
    globals()[name] = call
    return call


def _this(name):
    return globals().get(name) or __getattr__(name)


def gen(kind):
    out = c_uint()
    _this(f"Gen{kind}")(1, byref(out))
    return out.value


def delete(kind, name):
    _this(f"Delete{kind}")(1, byref(c_uint(name)))


def get_int(name):
    out = c_int()
    _this("GetIntegerv")(name, byref(out))
    return out.value


def is_gles():
    return b"OpenGL ES" in (_this("GetString")(VERSION) or b"")


def program(vertex, fragment):
    head = ("#version 300 es\nprecision highp float;\nprecision highp int;\n" if is_gles()
            else "#version 330 core\n")
    prog = _this("CreateProgram")()
    for kind, source in ((VERTEX_SHADER, vertex), (FRAGMENT_SHADER, fragment)):
        shader = _this("CreateShader")(kind)
        _this("ShaderSource")(shader, 1, byref(c_char_p((head + source).encode())), None)
        _this("CompileShader")(shader)
        _check(shader, COMPILE_STATUS, "GetShaderiv", "GetShaderInfoLog")
        _this("AttachShader")(prog, shader)
        _this("DeleteShader")(shader)
    _this("LinkProgram")(prog)
    _check(prog, LINK_STATUS, "GetProgramiv", "GetProgramInfoLog")
    return prog


def _check(obj, status, get, log):
    ok = c_int()
    _this(get)(obj, status, byref(ok))
    if not ok.value:
        text = create_string_buffer(4096)
        _this(log)(obj, 4096, None, text)
        raise GLError(text.value.decode(errors="replace"))


class Uniforms:
    """Sets uniforms by name: numbers, tuples of 3 or 4, or 16-float matrices."""

    def __init__(self, prog):
        self.prog, self.places = prog, {}

    def set(self, **values):
        for name, value in values.items():
            if name not in self.places:
                self.places[name] = _this("GetUniformLocation")(self.prog, name.encode())
            place = self.places[name]
            if isinstance(value, int):
                _this("Uniform1i")(place, value)
            elif isinstance(value, float):
                _this("Uniform1f")(place, value)
            elif len(value) == 16:
                _this("UniformMatrix4fv")(place, 1, 0, (c_float * 16)(*value))
            else:
                _this(f"Uniform{len(value)}f")(place, *value)
