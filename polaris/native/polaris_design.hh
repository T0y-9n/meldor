/* SPDX-License-Identifier: GPL-3.0-or-later */

struct PolarisReply {
  const char *data;
  size_t len;
  int rejected;
};
extern "C" void *polaris_evaluate(const char *data, size_t len, PolarisReply *reply);
extern "C" void polaris_release_reply(void *handle);

/* The public Texture.evaluate() uses scene color management and its fourth
 * component differs from the intensity used by modifiers for color textures.
 * Keep the RNA owner and GIL while sampling. No mesh or modifier is evaluated. */
static PyObject *bpy_meldor_texture_samples(PyObject * /*self*/, PyObject *args)
{
  PyObject *owner, *coords;
  if (!PyArg_ParseTuple(args, "OS:meldor_texture_samples", &owner, &coords)) {
    return nullptr;
  }
  if (BPy_StructRNA_Check(owner) &&
      pyrna_struct_validity_check(reinterpret_cast<BPy_StructRNA *>(owner)) == -1)
  {
    return nullptr;
  }
  const PointerRNA *ptr = pyrna_struct_as_ptr(owner, RNA_Texture);
  if (ptr == nullptr) {
    return nullptr;
  }
  const Py_ssize_t size = PyBytes_GET_SIZE(coords);
  constexpr Py_ssize_t stride = sizeof(float) * 3;
  if (size == 0 || size % stride || size / stride > 65536 || !ptr->data) {
    PyErr_SetString(PyExc_ValueError, "Expected 1 to 65536 packed float triples and a texture");
    return nullptr;
  }
  const char *src = PyBytes_AS_STRING(coords);
  const Py_ssize_t count = size / stride;
  PyObject *samples = PyBytes_FromStringAndSize(nullptr, count * 4 * sizeof(float));
  if (!samples) {
    return nullptr;
  }
  char *dst = PyBytes_AS_STRING(samples);
  Tex *texture = static_cast<Tex *>(ptr->data);
  for (Py_ssize_t i = 0; i < count; i++) {
    float co[3];
    std::memcpy(co, src + i * stride, sizeof(co));
    for (float x : co) {
      if (!std::isfinite(x) || std::abs(x) > 1.0e6f) {
        Py_DECREF(samples);
        PyErr_SetString(PyExc_ValueError, "Texture coordinate out of range");
        return nullptr;
      }
    }
    TexResult sample{};
    BKE_texture_get_value(texture, co, &sample, false);
    const float values[4] = {sample.trgba[0], sample.trgba[1], sample.trgba[2], sample.tin};
    std::memcpy(dst + i * sizeof(values), values, sizeof(values));
  }
  return samples;
}

extern "C" void *polaris_evaluate_binary(const char *header,
                                         size_t header_len,
                                         const char *data,
                                         size_t len,
                                         PolarisReply *reply);

static PyObject *polaris_finish_reply(void *handle, const PolarisReply &reply)
{
  if (handle == nullptr) {
    PyErr_SetString(PyExc_ValueError, "The model is invalid or exceeds the geometry limit");
    return nullptr;
  }

  PyObject *result = PyUnicode_DecodeUTF8(reply.data, Py_ssize_t(reply.len), "strict");
  polaris_release_reply(handle);
  if (result && reply.rejected) {
    PyErr_SetObject(PyExc_ValueError, result);
    Py_DECREF(result);
    return nullptr;
  }
  return result;
}

static PyObject *bpy_polaris_evaluate(PyObject * /*self*/, PyObject *text)
{
  if (!PyUnicode_Check(text)) {
    PyErr_SetString(PyExc_TypeError, "Expected a Polaris request string");
    return nullptr;
  }
  Py_ssize_t len = 0;
  const char *data = PyUnicode_AsUTF8AndSize(text, &len);
  if (!data) {
    return nullptr;
  }
  if (len <= 0 || len > 32 * 1024 * 1024) {
    PyErr_SetString(PyExc_ValueError, "Expected a non-empty request up to 32 MiB");
    return nullptr;
  }

  PolarisReply reply{};
  void *handle;
  Py_BEGIN_ALLOW_THREADS
  handle = polaris_evaluate(data, size_t(len), &reply);
  Py_END_ALLOW_THREADS
  return polaris_finish_reply(handle, reply);
}

static PyObject *bpy_polaris_evaluate_binary(PyObject * /*self*/, PyObject *args)
{
  PyObject *command, *bytes;
  if (!PyArg_ParseTuple(args, "US:polaris_evaluate_binary", &command, &bytes)) {
    return nullptr;
  }
  if (!PyBytes_CheckExact(bytes)) {
    PyErr_SetString(PyExc_TypeError, "Expected an immutable bytes object");
    return nullptr;
  }
  Py_ssize_t len;
  const char *header = PyUnicode_AsUTF8AndSize(command, &len);
  if (!header) {
    return nullptr;
  }
  const Py_ssize_t size = PyBytes_GET_SIZE(bytes);
  if (len <= 0 || len > 270336 || size > 512 * 1024 * 1024) {
    PyErr_SetString(PyExc_ValueError, "Binary request exceeds the size limit");
    return nullptr;
  }
  // The argument tuple owns both immutable objects until this call returns.
  const char *data = PyBytes_AS_STRING(bytes);
  PolarisReply reply{};
  void *handle;
  Py_BEGIN_ALLOW_THREADS
  handle = polaris_evaluate_binary(header, size_t(len), data, size_t(size), &reply);
  Py_END_ALLOW_THREADS
  return polaris_finish_reply(handle, reply);
}
