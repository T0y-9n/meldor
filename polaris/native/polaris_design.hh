/* SPDX-License-Identifier: GPL-3.0-or-later */

struct PolarisReply {
  const char *data;
  size_t len;
  int rejected;
};
extern "C" void *polaris_evaluate(const char *data, size_t len, PolarisReply *reply);
extern "C" void polaris_release_reply(void *handle);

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
    PyErr_SetString(PyExc_TypeError, "Expected immutable GLB bytes");
    return nullptr;
  }
  Py_ssize_t len;
  const char *header = PyUnicode_AsUTF8AndSize(command, &len);
  if (!header) {
    return nullptr;
  }
  const Py_ssize_t size = PyBytes_GET_SIZE(bytes);
  if (len <= 0 || len > 270336 || size > 512 * 1024 * 1024) {
    PyErr_SetString(PyExc_ValueError, "GLB inspection request exceeds the size limit");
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
