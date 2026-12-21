/* SPDX-License-Identifier: GPL-3.0-or-later */

struct PolarisReply {
  const char *data;
  size_t len;
  int rejected;
};
extern "C" void *polaris_evaluate(const char *data, size_t len, PolarisReply *reply);
extern "C" void polaris_release_reply(void *handle);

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
